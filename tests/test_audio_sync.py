"""Tests for per-scene audio-first sync, multi-voice speaker mapping, and manual overrides."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.orchestrator.state_machine import TopicHistoryStore, UploadRegistry
from src.schemas.artifacts import (
    ClipAsset,
    ScriptArtifact,
    SeriesInfo,
    TopicProposal,
    VideoAndAudioArtifact,
    YouTubeMetadata,
)
from src.utils.config import load_channel_config, load_character_bible
from src.utils.cost_estimator import BudgetGuard
from src.utils.ffmpeg_helpers import probe_media, synthesize_mock_clip, synthesize_mock_voiceover
from src.utils.free_tts import resolve_speaker_profile
from src.utils.stock_media import fetch_free_stock_asset, pick_scene_local_override
from src.workers import qa_critic, script_writer, video_creator


def _two_scene_script(run_id: str = "sync_001") -> ScriptArtifact:
    return ScriptArtifact(
        run_id=run_id,
        title="सुनसान स्टेशन की आवाज़ #Shorts",
        series_info=SeriesInfo(series_name="Rat ka Safar", part=1, total_parts=3),
        language="hi",
        target_duration_sec=30,
        hook="रात एक बजकर पंद्रह मिनट पर कोई पुकार रहा था।",
        scenes=[
            {
                "scene_id": 1,
                "duration_sec": 3,
                "speaker": "narrator",
                "visual_prompt": "9:16 dark foggy train platform night",
                "voiceover_text": "रात एक बजे स्टेशन पर कोई नहीं था, सिर्फ़ हवा की आवाज़ थी।",
                "voice_style": "deep suspenseful narration",
                "caption_text": "रात 1:00 बजे...",
            },
            {
                "scene_id": 2,
                "duration_sec": 3,
                "speaker": "character_b",
                "visual_prompt": "9:16 shadow behind glass window night",
                "voiceover_text": "अरे... पीछे मत मुड़ना!",
                "voice_style": "low eerie whisper",
                "caption_text": "पीछे मत मुड़ना!",
            },
        ],
        youtube_metadata=YouTubeMetadata(
            description="Horror story #Shorts",
            tags=["shorts", "hindi horror"],
            contains_synthetic_media=True,
        ),
    )


def test_speaker_profiles_map_distinct_voices_rate_and_pitch() -> None:
    cfg = load_channel_config()
    v_n, r_n, p_n = resolve_speaker_profile("narrator", "hi", cfg.free_media)
    v_a, r_a, p_a = resolve_speaker_profile("character_a", "hi", cfg.free_media)
    v_b, r_b, p_b = resolve_speaker_profile("character_b", "hi", cfg.free_media)

    assert v_n[0] == "hi-IN-MadhurNeural"
    assert v_a[0] == "hi-IN-SwaraNeural"
    assert v_b[0] == "hi-IN-MadhurNeural"
    assert (r_n, p_n) != (r_b, p_b)
    assert (r_a, p_a) != (r_n, p_n)


def test_per_scene_audio_first_sync_matches_clip_durations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scene TTS lengths (2.0s and 4.2s) drive clip durations — script 3s/3s never truncates audio."""
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.delenv("UNSPLASH_ACCESS_KEY", raising=False)
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)

    cfg = load_channel_config()
    cfg.free_media.local_backgrounds_dir = str(tmp_path / "empty_bg")
    cfg.free_media.custom_audio_dir = str(tmp_path / "empty_audio")
    bible = load_character_bible()
    script = _two_scene_script("sync_test_01")

    def _fake_scene_tts(*, scenes, output_dir, master_wav, language, settings, sample_rate=48000, lipsync_fps=12, strict_edge=False):
        # Simulate mismatched script estimates (3s+3s=6s) vs real spoken audio (2.0s+4.2s=6.2s)
        synthesize_mock_voiceover(master_wav, duration_sec=6.2, sample_rate=sample_rate)
        return {
            "provider": "edge_tts",
            "voices_used": ["edge_tts:hi-IN-MadhurNeural", "edge_tts:hi-IN-SwaraNeural"],
            "fallback_used": False,
            "output_wav": str(master_wav),
            "voiceover_duration_sec": 6.2,
            "scene_wavs": [],
            "scene_durations_sec": {1: 2.0, 2: 4.2},
            "scene_envelopes": {},
            "segments_meta": [
                {"scene_id": 1, "speaker": "narrator", "duration_sec": 2.0},
                {"scene_id": 2, "speaker": "character_b", "duration_sec": 4.2},
            ],
            "cost_usd": 0.0,
        }

    monkeypatch.setattr(video_creator, "synthesize_free_voiceover_scenes", _fake_scene_tts)
    res = video_creator.run(
        run_id="sync_test_01",
        script=script,
        config=cfg,
        bible=bible,
        run_dir=tmp_path / "run",
        budget=BudgetGuard(tmp_path, cfg),
        mock=False,
    )
    art = res["artifact"]
    assert res["cost_usd"] == 0.0
    assert art.voiceover_source == "tts"
    assert abs(art.clips[0].duration_sec - 2.0) <= 0.15
    assert abs(art.clips[1].duration_sec - 4.2) <= 0.15
    assert abs(sum(c.duration_sec for c in art.clips) - art.voiceover_duration_sec) <= 0.3

    qa = qa_critic.evaluate_stage(
        stage="video_creator",
        artifact=art,
        config=cfg,
        runs_dir=tmp_path,
        topic_store=TopicHistoryStore(tmp_path),
        upload_registry=UploadRegistry(tmp_path),
        mock=False,
    )
    assert qa.passed is True


def test_manual_voiceover_and_scene_background_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.setenv("UNSPLASH_ACCESS_KEY", "should-never-be-called")

    audio_dir = tmp_path / "custom_audio"
    audio_dir.mkdir()
    manual_wav = audio_dir / "voiceover.wav"
    synthesize_mock_voiceover(manual_wav, duration_sec=4.0, sample_rate=48000)

    bg_dir = tmp_path / "custom_bg"
    bg_dir.mkdir()
    scene1_vid = bg_dir / "scene_01.mp4"
    synthesize_mock_clip(scene1_vid, duration_sec=2.0, scene_id=1, label="CUSTOM", width=640, height=360, fps=30)

    # Confirm scene-numbered override takes priority BEFORE Unsplash API
    hit = pick_scene_local_override(bg_dir, scene_id=1)
    assert hit is not None
    assert hit["provider"] == "local_scene_override"
    assert Path(hit["path"]) == scene1_vid

    hit_via_fetch = fetch_free_stock_asset(
        query="dark train",
        dest_dir=tmp_path / "dl",
        scene_id=1,
        unsplash_access_key="should-never-be-called",
        local_backgrounds_dir=bg_dir,
    )
    assert hit_via_fetch is not None
    assert hit_via_fetch["provider"] == "local_scene_override"

    cfg = load_channel_config()
    cfg.free_media.custom_audio_dir = str(audio_dir)
    cfg.free_media.local_backgrounds_dir = str(bg_dir)
    script = _two_scene_script("override_01")

    res = video_creator.run(
        run_id="override_01",
        script=script,
        config=cfg,
        bible=load_character_bible(),
        run_dir=tmp_path / "run_ov",
        budget=BudgetGuard(tmp_path, cfg),
        mock=False,
    )
    art = res["artifact"]
    assert art.voiceover_source == "manual_override"
    assert art.tts_model_used == "manual:voiceover.wav"
    assert abs(art.voiceover_duration_sec - 4.0) <= 0.15
    assert "local_scene_override" in art.clips[0].model_used
    # Shorter 2s custom landscape clip was looped + cropped to 1080x1920 matching allocated VO duration
    info1 = probe_media(Path(art.clips[0].path))
    assert info1["width"] == 1080 and info1["height"] == 1920
    assert abs(sum(c.duration_sec for c in art.clips) - 4.0) <= 0.3


def test_qa_critic_detects_audio_video_drift_mismatch(tmp_path: Path) -> None:
    cfg = load_channel_config()
    fake_clip = tmp_path / "c.mp4"
    fake_vo = tmp_path / "v.wav"
    fake_clip.write_bytes(b"mp4")
    fake_vo.write_bytes(b"wav")
    bad_art = VideoAndAudioArtifact(
        run_id="drift_001",
        clips=[
            ClipAsset(
                scene_id=1,
                path=str(fake_clip),
                duration_sec=42.0,
                width=1080,
                height=1920,
                model_used="test",
            )
        ],
        voiceover_path=str(fake_vo),
        voiceover_duration_sec=56.184,
        tts_model_used="edge_tts:hi-IN-MadhurNeural",
        video_model_used="unsplash",
    )
    qa = qa_critic.evaluate_stage(
        stage="video_creator",
        artifact=bad_art,
        config=cfg,
        runs_dir=tmp_path,
        topic_store=TopicHistoryStore(tmp_path),
        upload_registry=UploadRegistry(tmp_path),
        mock=False,
    )
    assert qa.passed is False
    assert any("drift" in issue.lower() for issue in qa.blocking_issues)


def test_script_writer_prompt_includes_hindi_pacing_and_speaker_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_channel_config()
    topic = TopicProposal(
        run_id="p_001",
        topic_id="t1",
        title_idea="खाली डिब्बा",
        hook_angle="रात एक बजे कोई खड़ा था।",
        series_info=SeriesInfo(series_name="Rat ka Safar", part=1, total_parts=3),
        language="hi",
        niche="horror",
    )
    res = script_writer.run(
        run_id="p_001",
        topic=topic,
        config=cfg,
        bible=load_character_bible(),
        budget=BudgetGuard(tmp_path, cfg),
        mock=True,
    )
    prompt = res["prompt"]
    assert "bolchaal ki bhasha" in prompt
    assert "aarav" in prompt and "buzurg_tt" in prompt and "shadow_entity" in prompt
    assert "90-112 words" in prompt
    assert "Hindi words" in prompt
