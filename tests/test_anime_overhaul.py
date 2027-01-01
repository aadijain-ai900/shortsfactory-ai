"""Comprehensive tests for ShortsFactory AI v2 genuine anime horror overhaul."""

from __future__ import annotations

import json
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from src.orchestrator.manager import ManagerOrchestrator
from src.orchestrator.state_machine import DailyLockStore, TopicHistoryStore, current_ist_date
from src.schemas.artifacts import (
    ChannelConfig,
    EditedVideoArtifact,
    PublishMode,
    SceneSpec,
    SeriesInfo,
    TopicProposal,
)
from src.utils.config import load_channel_config, load_character_bible
from src.utils.ffmpeg_helpers import compute_motion_delta, write_ass_captions
from src.utils.free_tts import extract_lipsync_envelope
from src.workers import qa_critic, script_writer
from src.workers.animation_engine import resolve_engine_for_character
from src.workers.gemini_client import GeminiClientWrapper


def _make_wav(path: Path, freq_hz: float = 220.0, duration_sec: float = 2.0, amp: float = 0.5) -> Path:
    sr = 48000
    t = np.linspace(0, duration_sec, int(sr * duration_sec), endpoint=False)
    # Modulate amplitude so lip-sync envelope shows clear open/closed transitions
    mod = 0.5 + 0.5 * np.sin(2 * np.pi * 2.5 * t)
    samples = amp * mod * np.sin(2 * np.pi * freq_hz * t)
    pcm = np.clip(samples * 32767.0, -32768, 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def test_zero_spend_guard_blocks_paid_primary_and_fallback_models() -> None:
    cfg = load_channel_config()
    assert cfg.is_free_mode is True
    assert cfg.channel.daily_budget_usd == 0.0

    for bad_model in (
        "gemini-omni-1.2-flash",
        "gemini-nano-banana-2.1",
        "gemini-3.8-flash-tts",
        "gemini-2.5-flash-image",
        "gemini-3.1-flash-image",
        "gemini-3.1-pro",
        "veo-3.1-preview",
        "imagen-3.0",
    ):
        with pytest.raises((PermissionError, ValueError)):
            cfg.assert_model_allowed_for_cost_mode(bad_model, purpose="test")

    # Paid model slipped into fallback_text_models MUST be blocked before calling client
    bad_cfg = cfg.model_copy(deep=True)
    bad_cfg.models.fallback_text_models = ["gemini-3.6-flash", "gemini-3.1-flash-image"]
    wrapper = GeminiClientWrapper(bad_cfg)
    with pytest.raises(PermissionError, match="ZERO-SPEND GUARD"):
        wrapper.generate_json("hello", stage="topic_scout", client_override=SimpleNamespace())


def test_gemini_fallback_chain_switches_on_503_504_429() -> None:
    cfg = load_channel_config()
    cfg.models.text_model = "gemini-3.8-flash"
    cfg.models.fallback_text_models = ["gemini-3.6-flash", "gemini-3.5-flash-lite"]
    cfg.retries.gemini_max_attempts = 2
    cfg.retries.gemini_retry_delays_sec = [0.01, 0.02]
    cfg.retries.gemini_retry_jitter_sec = 0.0

    calls: list[str] = []

    class FakeErr(RuntimeError):
        def __init__(self, code: int, msg: str) -> None:
            super().__init__(msg)
            self.code = code

    class FakeModels:
        def generate_content(self, *, model: str, contents: str, config):
            calls.append(model)
            if model == "gemini-3.8-flash":
                raise FakeErr(504, "504 DEADLINE_EXCEEDED")
            if model == "gemini-3.6-flash":
                raise FakeErr(503, "503 UNAVAILABLE")
            return SimpleNamespace(text='{"ok": true, "model": "gemini-3.5-flash-lite"}')

    fake_client = SimpleNamespace(models=FakeModels())
    wrapper = GeminiClientWrapper(cfg)
    parsed, cost = wrapper.generate_json(
        "test",
        stage="topic_scout",
        client_override=fake_client,
        sleep_fn=lambda _: None,
    )
    assert parsed["ok"] is True
    assert cost == 0.0
    assert wrapper.last_model_used == "gemini-3.5-flash-lite"
    assert calls == [
        "gemini-3.8-flash", "gemini-3.8-flash",
        "gemini-3.6-flash", "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
    ]


def test_stage1_normalization_maps_anime_fields_and_aliases() -> None:
    cfg = load_channel_config()
    topic = TopicProposal(
        run_id="t1",
        topic_id="coach-s7-pt1",
        title_idea="कोच S-7 में कौन था?",
        hook_angle="रात एक पंद्रह पर घड़ी रुक गई।",
        series_info=SeriesInfo(series_name="Rat ka Safar", part=1, total_parts=6),
        language="hi",
        niche=cfg.channel.niche,
    )
    raw = {
        "video_title": "कोच S-7 में कौन था? #Shorts",
        "opening_hook": "रात एक पंद्रह...",
        "scenes": [
            {
                "scene_number": 1,
                "duration": "7s",
                "role": "old railway tt",
                "actor": "buzurg_tt",
                "mood": "serious",
                "pose": "point warning",
                "camera": "pull in",
                "location": "corridor",
                "sound": "door_creak",
                "music": "dark_drone",
                "prompt": "Elderly TT holding glowing lantern inside dim navy train corridor.",
                "narration": "बेटा... खिड़की के शीशे में दोबारा मत देखना।",
                "subtitle": "शीशे में मत देखना...",
            }
        ],
    }
    norm = script_writer.normalize_script_payload(raw, run_id="t1", topic=topic, config=cfg, cost_usd=0.0)
    sc = norm["scenes"][0]
    assert sc["scene_id"] == 1
    assert sc["duration_sec"] == 7
    assert sc["speaker"] == "buzurg_tt"
    assert sc["character"] == "buzurg_tt"
    assert sc["action_pose"] == "point_warning"
    assert sc["environment"] == "dim_corridor"
    assert sc["camera_move"] == "dolly_in"
    assert sc["sfx_cue"] == "door_creak"


def test_60_day_topic_dedup_and_ist_daily_lock(tmp_path: Path) -> None:
    store = TopicHistoryStore(tmp_path, state_dir=tmp_path, dedup_days=60)
    store.record(
        run_id="2026-12-30_001",
        topic_id="coach-s7-pt1",
        title="ट्रेन के खाली डिब्बे में कौन था? #Shorts",
        series_name="Rat ka Safar",
        part=1,
        total_parts=6,
        premise="रात एक पंद्रह पर आरव की घड़ी रुक गई।",
        mock=False,
    )
    assert store.is_duplicate("coach-s7-pt1", "अलग शीर्षक", premise="other") is True
    assert store.is_duplicate("new-id", "ट्रेन के खाली डिब्बे में कौन था") is True
    assert store.is_duplicate("new-id", "बंगले की बंद खिड़की", premise="completely fresh premise") is False

    # IST daily lock skips duplicate live run cleanly
    lock = DailyLockStore(tmp_path)
    today_ist = current_ist_date("Asia/Kolkata")
    assert lock.is_locked_today("Asia/Kolkata") is False
    lock.mark_success(run_id="2026-12-31_001", topic_id="coach-s7-pt1", date_ist=today_ist)
    assert lock.is_locked_today("Asia/Kolkata") is True

    cfg = load_channel_config()
    mgr = ManagerOrchestrator(config=cfg, bible=load_character_bible(), runs_dir=tmp_path / "runs", state_dir=tmp_path)
    state = mgr.run(mock=False, force_run=False)
    assert "IST daily lock already satisfied" in (state.error_reason or "")


def test_lipsync_envelope_and_devanagari_ass_subtitles(tmp_path: Path) -> None:
    wav_file = _make_wav(tmp_path / "speech.wav", duration_sec=2.0)
    env_file = tmp_path / "lipsync.json"
    values = extract_lipsync_envelope(wav_file, fps=12, output_json=env_file)
    assert 22 <= len(values) <= 26
    assert max(values) >= 0.7
    assert min(values) <= 0.35
    saved = json.loads(env_file.read_text(encoding="utf-8"))
    assert saved["fps"] == 12

    cfg = load_channel_config()
    ass_path = tmp_path / "captions.ass"
    write_ass_captions(
        output_path=ass_path,
        segments=[{"start_sec": 0.12, "end_sec": 2.40, "text": "रात 1:15 बजे... डिब्बा खाली था!"}],
        font_name="Noto Sans Devanagari",
        media=cfg.media,
        width=1080,
        height=1920,
    )
    txt = ass_path.read_text(encoding="utf-8")
    assert "Noto Sans Devanagari" in txt
    assert "रात 1:15 बजे... डिब्बा खाली था!" in txt
    assert "Dialogue: 0,0:00:00.12,0:00:02.40" in txt


def test_rig_2d_renders_with_nonzero_motion_and_qa_rejects_static_slideshow(tmp_path: Path) -> None:
    from scripts.render_2d_rig import render_2d_scene

    wav_file = _make_wav(tmp_path / "sc1.wav", duration_sec=2.2)
    env_json = tmp_path / "sc1_env.json"
    extract_lipsync_envelope(wav_file, fps=12, output_json=env_json)

    anim_mp4 = tmp_path / "anim_scene.mp4"
    res = render_2d_scene({
        "scene_id": 1,
        "output_path": str(anim_mp4),
        "duration_sec": 2.2,
        "render_fps": 12,
        "output_fps": 30,
        "width": 360,
        "height": 640,
        "output_width": 1080,
        "output_height": 1920,
        "character": "aarav",
        "emotion": "panic",
        "action_pose": "talk_panic",
        "camera_move": "shake",
        "environment": "sleeper_coach",
        "lipsync_json": str(env_json),
    })
    assert res["engine"] == "rig_2d"
    assert anim_mp4.exists() and anim_mp4.stat().st_size > 10_000
    anim_delta = compute_motion_delta(anim_mp4, sample_interval_sec=0.5)
    assert anim_delta >= 0.8, f"Expected genuine animation motion delta >= 0.8, got {anim_delta}"

    # Create a completely static slideshow video & confirm QA gate REJECTS it
    static_mp4 = tmp_path / "static_slideshow.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x0B1320:s=1080x1920:r=30:d=3.0",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=48000",
            "-t", "3.0", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", str(static_mp4),
        ],
        check=True,
        capture_output=True,
    )
    static_delta = compute_motion_delta(static_mp4, sample_interval_sec=0.5)
    assert static_delta < 0.2

    cfg = load_channel_config()
    bad_art = EditedVideoArtifact(
        run_id="qa_fail_test",
        output_video_path=str(static_mp4),
        video_sha256="a" * 64,
        width=1080,
        height=1920,
        fps=30.0,
        duration_sec=35.0,
        video_duration_sec=35.0,
        audio_duration_sec=35.0,
        has_audio=True,
        mean_volume_db=-90.0,  # Silent audio!
        max_volume_db=-90.0,
        motion_delta_mean=static_delta,  # Static slideshow!
        font_used="/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        file_size_bytes=static_mp4.stat().st_size,
        estimated_cost_usd=0.0,
    )
    from src.orchestrator.state_machine import UploadRegistry

    report = qa_critic.evaluate_stage(
        stage="video_editor",
        artifact=bad_art,
        config=cfg,
        runs_dir=tmp_path,
        topic_store=TopicHistoryStore(tmp_path),
        upload_registry=UploadRegistry(tmp_path),
        mock=False,
    )
    assert report.passed is False
    assert any("mean=-90.0" in issue for issue in report.blocking_issues)
    assert any("motion_delta_mean=" in issue for issue in report.blocking_issues)


def test_no_mock_fallback_and_missing_rig_fail_loudly(tmp_path: Path) -> None:
    cfg = load_channel_config()
    mgr = ManagerOrchestrator(config=cfg, bible=load_character_bible(), runs_dir=tmp_path / "runs", state_dir=tmp_path)
    with pytest.raises(ValueError, match="no-mock-fallback"):
        mgr.run(mock=True, no_mock_fallback=True)

    missing_cfg = cfg.model_copy(deep=True)
    missing_cfg.animation.assets_characters_dir = str(tmp_path / "empty_chars")
    with pytest.raises(RuntimeError, match="GENUINE ANIMATION ERROR"):
        resolve_engine_for_character("aarav", missing_cfg)
