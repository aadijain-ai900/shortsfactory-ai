"""Tests verifying strict zero-cost free mode (₹0 spend guard, Unsplash tracking/attribution, free TTS, fallbacks, 429)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

from src.orchestrator.retry_policy import is_terminal_error
from src.schemas.artifacts import (
    CharacterBible,
    EditedVideoArtifact,
    PublishMode,
    ScriptArtifact,
    SeriesInfo,
    YouTubeMetadata,
)
from src.utils.config import load_channel_config, load_character_bible
from src.utils.cost_estimator import BudgetGuard
from src.utils.free_tts import select_edge_tts_voice, synthesize_free_voiceover
from src.utils.stock_media import build_stock_query, fetch_free_stock_asset
from src.workers import thumbnail_creator, video_creator, video_publisher
from src.workers.gemini_client import (
    GeminiClientWrapper,
    GeminiFreeTierRateLimitError,
)


def _sample_script(run_id: str = "free_001") -> ScriptArtifact:
    return ScriptArtifact(
        run_id=run_id,
        title="अंधेरी सुरंग का रहस्य #Shorts",
        series_info=SeriesInfo(series_name="Rat ka Safar", part=1, total_parts=3),
        language="hi",
        target_duration_sec=30,
        hook="रात 1 बजे सुरंग में कोई खड़ा था।",
        scenes=[
            {
                "scene_id": 1,
                "duration_sec": 3,
                "visual_prompt": "9:16 vertical dark foggy forest night corridor",
                "voiceover_text": "रात के अंधेरे में जंगल शांत था।",
                "voice_style": "whispered suspense",
                "caption_text": "रात के अंधेरे में...",
            }
        ],
        youtube_metadata=YouTubeMetadata(
            description="Dark horror story #Shorts",
            tags=["shorts", "hindi horror"],
            contains_synthetic_media=True,
        ),
    )


def test_default_config_is_free_mode_with_zero_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COST_MODE", raising=False)
    cfg = load_channel_config()
    assert cfg.channel.cost_mode == "free"
    assert cfg.is_free_mode is True
    assert cfg.channel.daily_budget_usd == 0.0
    assert cfg.free_media.stock_primary == "unsplash"


def test_paid_endpoints_hard_blocked_in_free_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-free-tier-key-123456")
    cfg = load_channel_config()
    client = GeminiClientWrapper(cfg)

    with pytest.raises(PermissionError, match="ZERO-SPEND GUARD"):
        client.generate_video_clip("dark corridor", 5, tmp_path / "v.mp4")

    with pytest.raises(PermissionError, match="ZERO-SPEND GUARD"):
        client.generate_image("dark poster", tmp_path / "i.png")

    with pytest.raises(PermissionError, match="ZERO-SPEND GUARD"):
        client.generate_tts_audio([{"text": "नमस्ते", "style": "whisper"}], tmp_path / "a.wav")

    # Paid-only text model also blocked in free mode
    cfg.models.text_model = "gemini-4-carbon"
    with pytest.raises(PermissionError, match="ZERO-SPEND GUARD"):
        client.generate_json("hello")


def test_gemini_429_retries_briefly_then_halts_cleanly_without_paid_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-free-tier-key-123456")
    cfg = load_channel_config()
    cfg.models.fallback_text_models = []
    cfg.retries.gemini_max_attempts = 2
    cfg.retries.gemini_retry_delays_sec = [3.0]
    cfg.retries.gemini_retry_jitter_sec = 0.0
    client = GeminiClientWrapper(cfg)

    class Fake429Error(Exception):
        code = 429

    fake_sdk = MagicMock()
    fake_sdk.models.generate_content.side_effect = Fake429Error("429 RESOURCE_EXHAUSTED")
    sleeps: list[float] = []

    with pytest.raises(GeminiFreeTierRateLimitError, match="refusing any paid fallback"):
        client.generate_json(
            "write topic",
            stage="topic_scout",
            client_override=fake_sdk,
            sleep_fn=sleeps.append,
            jitter_fn=lambda a, b: 0.0,
        )

    assert fake_sdk.models.generate_content.call_count == 2
    assert sleeps == [3.0]
    assert is_terminal_error(GeminiFreeTierRateLimitError("429")) is True


def test_edge_tts_dynamic_voice_selection_and_gtts_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_voices = [
        {"ShortName": "en-US-AriaNeural", "Locale": "en-US"},
        {"ShortName": "hi-IN-SwaraNeural", "Locale": "hi-IN"},
        {"ShortName": "hi-IN-MadhurNeural", "Locale": "hi-IN"},
    ]
    chosen = select_edge_tts_voice(
        locale="hi-IN",
        preferred_voices=["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"],
        available_voices=fake_voices,
    )
    assert chosen == "hi-IN-MadhurNeural"

    chosen_fallback = select_edge_tts_voice(
        locale="hi-IN",
        preferred_voices=["hi-IN-NonExistentNeural"],
        available_voices=[{"ShortName": "hi-IN-AltVoiceNeural", "Locale": "hi-IN"}],
    )
    assert chosen_fallback == "hi-IN-AltVoiceNeural"

    from src.utils import free_tts

    def _boom(*args, **kwargs):
        raise RuntimeError("edge-tts network down")

    def _fake_gtts(text: str, lang: str, output_mp3: Path) -> Path:
        output_mp3.write_bytes(b"fake-mp3")
        return output_mp3

    def _fake_conv(src: Path, dst: Path, sample_rate: int = 48000, pad_sec: float = 0.0) -> Path:
        dst.write_bytes(b"fake-wav")
        return dst

    monkeypatch.setattr(free_tts, "select_edge_tts_voice", _boom)
    monkeypatch.setattr(free_tts, "_synthesize_gtts", _fake_gtts)
    monkeypatch.setattr(free_tts, "_convert_audio_to_wav", _fake_conv)

    cfg = load_channel_config()
    meta = synthesize_free_voiceover(
        text="रात का सफ़र",
        output_wav=tmp_path / "vo.wav",
        language="hi",
        settings=cfg.free_media,
    )
    assert meta["provider"] == "gtts"
    assert meta["fallback_used"] is True
    assert meta["cost_usd"] == 0.0
    assert (tmp_path / "vo.wav").exists()


def test_unsplash_primary_search_download_tracking_and_youtube_attribution(tmp_path: Path) -> None:
    events: list[str] = []

    def unsplash_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.unsplash.com/search/photos" in url:
            events.append("search")
            assert request.headers["Authorization"] == "Client-ID test-unsplash-key"
            assert request.url.params["orientation"] == "portrait"
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "u123",
                            "width": 1600,
                            "height": 2400,
                            "urls": {"regular": "https://images.unsplash.test/dark_train.jpg"},
                            "links": {
                                "download_location": "https://api.unsplash.com/photos/u123/download?ixid=abc"
                            },
                            "user": {
                                "name": "Aarav Mehta",
                                "username": "aaravm",
                                "links": {"html": "https://unsplash.com/@aaravm"},
                            },
                        }
                    ]
                },
            )
        if "api.unsplash.com/photos/u123/download" in url:
            events.append("download_location")
            assert request.headers["Authorization"] == "Client-ID test-unsplash-key"
            return httpx.Response(200, json={"url": "https://images.unsplash.test/dark_train.jpg"})
        if "images.unsplash.test/dark_train.jpg" in url:
            events.append("download_image")
            return httpx.Response(200, content=b"FAKE_JPEG_BYTES")
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(unsplash_handler)) as c:
        res = fetch_free_stock_asset(
            query=build_stock_query("9:16 dark foggy train window rain"),
            dest_dir=tmp_path,
            scene_id=1,
            unsplash_access_key="test-unsplash-key",
            pixabay_api_key="pb-unused",
            pexels_api_key="px-unused",
            client_override=c,
        )

    assert res is not None
    assert res["provider"] == "unsplash"
    assert res["media_type"] == "image"
    assert res["download_location_triggered"] is True
    assert res["photographer"] == "Aarav Mehta"
    assert "Photo by Aarav Mehta on Unsplash" in res["attribution"]
    assert events == ["search", "download_location", "download_image"]
    assert Path(res["path"]).read_bytes() == b"FAKE_JPEG_BYTES"

    # Confirm attribution flows into YouTube description draft
    cfg = load_channel_config()
    payload = video_publisher.build_youtube_payload(
        _sample_script(),
        cfg,
        PublishMode.PRIVATE_REVIEW,
        attributions=[res["attribution"]],
    )
    assert "Credits:" in payload["snippet"]["description"]
    assert "Photo by Aarav Mehta on Unsplash" in payload["snippet"]["description"]


def test_stock_fallbacks_pixabay_pexels_and_local_backgrounds(tmp_path: Path) -> None:
    # 1. Unsplash empty -> Pixabay fallback
    def pixabay_handler(request: httpx.Request) -> httpx.Response:
        if "api.unsplash.com" in str(request.url):
            return httpx.Response(200, json={"results": []})
        if "pixabay.com/api/videos/" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "hits": [
                        {
                            "id": 901,
                            "videos": {
                                "large": {
                                    "url": "https://cdn.pixabay.test/dark_clip.mp4",
                                    "width": 1080,
                                    "height": 1920,
                                }
                            },
                        }
                    ]
                },
            )
        if "cdn.pixabay.test/dark_clip.mp4" in str(request.url):
            return httpx.Response(200, content=b"PIXABAY_MP4")
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(pixabay_handler)) as c:
        res_pb = fetch_free_stock_asset(
            query="dark forest",
            dest_dir=tmp_path / "dl1",
            scene_id=1,
            unsplash_access_key="un-empty",
            pixabay_api_key="pb-test-key",
            pexels_api_key="px-unused",
            client_override=c,
        )
    assert res_pb is not None and res_pb["provider"] == "pixabay"

    # 2. Pixabay empty too -> Pexels secondary fallback
    def pexels_handler(request: httpx.Request) -> httpx.Response:
        if "pixabay.com" in str(request.url) or "api.unsplash.com" in str(request.url):
            return httpx.Response(200, json={"results": [], "hits": []})
        if "api.pexels.com/videos/search" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "videos": [
                        {
                            "id": 77,
                            "video_files": [
                                {
                                    "file_type": "video/mp4",
                                    "link": "https://cdn.pexels.test/fog.mp4",
                                    "width": 1080,
                                    "height": 1920,
                                }
                            ],
                        }
                    ]
                },
            )
        if "cdn.pexels.test/fog.mp4" in str(request.url):
            return httpx.Response(200, content=b"PEXELS_MP4")
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(pexels_handler)) as c:
        res_px = fetch_free_stock_asset(
            query="dark fog",
            dest_dir=tmp_path / "dl2",
            scene_id=2,
            unsplash_access_key="un-empty",
            pixabay_api_key="pb-empty",
            pexels_api_key="px-test-key",
            client_override=c,
        )
    assert res_px is not None and res_px["provider"] == "pexels"

    # 3. No stock API keys -> picks local assets/backgrounds/ file
    local_dir = tmp_path / "backgrounds"
    local_dir.mkdir()
    local_photo = local_dir / "moody_forest.jpg"
    local_photo.write_bytes(b"LOCAL_BG_BYTES")
    res_local = fetch_free_stock_asset(
        query="dark forest",
        dest_dir=tmp_path / "dl3",
        scene_id=1,
        unsplash_access_key="",
        pixabay_api_key="",
        pexels_api_key="",
        local_backgrounds_dir=local_dir,
    )
    assert res_local is not None
    assert res_local["provider"] == "local"
    assert res_local["media_type"] == "image"
    assert Path(res_local["path"]) == local_photo

    # 4. No keys & empty local dir -> returns None (triggers procedural FFmpeg fallback)
    empty_dir = tmp_path / "empty_bg"
    empty_dir.mkdir()
    assert (
        fetch_free_stock_asset(
            query="dark forest",
            dest_dir=tmp_path / "dl4",
            scene_id=1,
            unsplash_access_key="",
            pixabay_api_key="",
            pexels_api_key="",
            local_backgrounds_dir=empty_dir,
        )
        is None
    )


def test_free_video_creator_procedural_fallback_and_free_thumbnail_zero_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.delenv("UNSPLASH_ACCESS_KEY", raising=False)
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    cfg = load_channel_config()
    cfg.animation.strict_genuine_animation = False
    cfg.animation.allow_stock_photos = True
    cfg.free_media.local_backgrounds_dir = str(tmp_path / "no_local_bg")
    cfg.free_media.custom_audio_dir = str(tmp_path / "no_custom_audio")
    bible: CharacterBible = load_character_bible()
    script = _sample_script("free_proc_001")
    budget = BudgetGuard(tmp_path, cfg)

    def _fake_vo_scenes(*, scenes, output_dir, master_wav, language, settings, sample_rate: int = 48000, lipsync_fps: int = 12, strict_edge: bool = False):
        from src.utils.ffmpeg_helpers import synthesize_mock_voiceover

        synthesize_mock_voiceover(master_wav, duration_sec=3.0, sample_rate=sample_rate)
        return {
            "provider": "edge_tts",
            "voices_used": ["edge_tts:hi-IN-MadhurNeural"],
            "fallback_used": False,
            "output_wav": str(master_wav),
            "voiceover_duration_sec": 3.0,
            "scene_wavs": [str(master_wav)],
            "scene_durations_sec": {int(scenes[0]["scene_id"]): 3.0},
            "scene_envelopes": {},
            "segments_meta": [{"scene_id": int(scenes[0]["scene_id"]), "duration_sec": 3.0}],
            "cost_usd": 0.0,
        }

    monkeypatch.setattr(video_creator, "synthesize_free_voiceover_scenes", _fake_vo_scenes)

    res = video_creator.run(
        run_id="free_proc_001",
        script=script,
        config=cfg,
        bible=bible,
        run_dir=tmp_path / "free_proc_001",
        budget=budget,
        mock=False,
    )
    assert res["cost_usd"] == 0.0
    art = res["artifact"]
    assert "ffmpeg-procedural" in art.video_model_used
    assert art.clips[0].width == 1080
    assert art.clips[0].height == 1920
    assert Path(art.clips[0].path).exists()
    assert Path(art.voiceover_path).exists()

    edited = EditedVideoArtifact(
        run_id="free_proc_001",
        output_video_path=art.clips[0].path,
        video_sha256="a" * 64,
        width=1080,
        height=1920,
        fps=30.0,
        duration_sec=3.0,
        has_audio=False,
        file_size_bytes=Path(art.clips[0].path).stat().st_size,
    )
    thumb_res = thumbnail_creator.run(
        run_id="free_proc_001",
        script=script,
        edited_video=edited,
        config=cfg,
        bible=bible,
        run_dir=tmp_path / "free_proc_001",
        budget=budget,
        mock=False,
    )
    assert thumb_res["cost_usd"] == 0.0
    assert thumb_res["artifact"].model_used == "ffmpeg-hero-pillow (free)"
    assert Path(thumb_res["artifact"].thumbnail_path).exists()
