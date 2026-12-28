"""Tests for Stage 1 structured JSON output schema, alias normalization, and fail-fast SDK timeouts."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.schemas.artifacts import SeriesInfo, TopicProposal
from src.utils.config import load_channel_config, load_character_bible
from src.utils.cost_estimator import BudgetGuard
from src.workers import script_writer, topic_scout
from src.workers.gemini_client import GeminiClientWrapper


def _sample_topic(run_id: str = "norm_001") -> TopicProposal:
    return TopicProposal(
        run_id=run_id,
        topic_id="coach-s7-pt1",
        title_idea="ट्रेन के खाली डिब्बे में कौन था?",
        hook_angle="रात 1:15 बजे S-7 डिब्बे में कोई नहीं था... सिवाय शीशे के।",
        series_info=SeriesInfo(series_name="Rat ka Safar", part=1, total_parts=3),
        language="hi",
        niche="Dark atmospheric horror & mystery stories",
        keywords=["shorts", "hindi horror"],
    )


def test_script_writer_normalizes_scene_number_and_mismatched_keys(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-free-tier-key-123456")
    cfg = load_channel_config()
    bible = load_character_bible()
    topic = _sample_topic()

    captured: dict = {}

    def _fake_generate_json(self, prompt: str, *, response_schema=None, **kwargs):
        captured["prompt"] = prompt
        captured["response_schema"] = response_schema
        return (
            {
                "video_title": "ट्रेन का खाली डिब्बा #Shorts",
                "opening_hook": "रात 1:15 बजे शीशे में कोई खड़ा था।",
                "scenes": [
                    {
                        "scene_number": 1,
                        "duration": "7s",
                        "image_prompt": "9:16 vertical dark sleeper coach corridor",
                        "narration": "ट्रेन खाली थी लेकिन आवाज़ आई।",
                        "tone": "whispered suspense",
                        "caption": "रात 1:15 बजे...",
                        "sound_effects": ["distant train horn", "wind"],
                    },
                    {
                        "scene_number": 4,
                        "duration_seconds": 8.0,
                        "visual_description": "9:16 vertical reflection staring through rain glass",
                        "dialogue": "उसने पलक झपकाई पर अक्स नहीं हिला।",
                        "subtitle": "उसका अक्स हिला ही नहीं",
                        "audio_cue": "glass hum",
                    },
                    {
                        "scene_number": 5,
                        "duration": 7,
                        "prompt": "9:16 vertical foggy platform clock stuck at 1:15",
                        "voiceover": "दरवाज़ा धीरे-धीरे खुल गया।",
                        "on_screen_text": "पीछे मत मुड़ना",
                        "sound": "door creak",
                    },
                ],
            },
            0.0,
        )

    monkeypatch.setattr(GeminiClientWrapper, "generate_json", _fake_generate_json)

    res = script_writer.run(
        run_id="norm_001",
        topic=topic,
        config=cfg,
        bible=bible,
        budget=BudgetGuard(tmp_path, cfg),
        mock=False,
    )
    art = res["artifact"]
    assert res["cost_usd"] == 0.0
    assert art.title == "ट्रेन का खाली डिब्बा #Shorts"
    assert [s.scene_id for s in art.scenes] == [1, 4, 5]
    assert [s.duration_sec for s in art.scenes] == [7, 8, 7]
    assert art.scenes[0].sfx == "distant train horn, wind"
    assert art.scenes[1].voiceover_text == "उसने पलक झपकाई पर अक्स नहीं हिला।"
    assert art.scenes[2].caption_text == "पीछे मत मुड़ना"
    assert art.youtube_metadata.contains_synthetic_media is True

    # Confirm explicit canonical names appear in prompt AND structured schema was passed
    assert "scene_id" in captured["prompt"]
    assert "visual_prompt" in captured["prompt"]
    assert "voiceover_text" in captured["prompt"]
    assert "caption_text" in captured["prompt"]
    scene_req = captured["response_schema"]["properties"]["scenes"]["items"]["required"]
    for key in ("scene_id", "duration_sec", "visual_prompt", "voiceover_text", "voice_style", "caption_text", "sfx"):
        assert key in scene_req


def test_canonical_keys_are_never_overwritten_by_aliases() -> None:
    cfg = load_channel_config()
    topic = _sample_topic()
    normalized = script_writer.normalize_script_payload(
        {
            "title": "Canonical Title #Shorts",
            "video_title": "Alias Title",
            "hook": "Canonical hook",
            "scenes": [
                {
                    "scene_id": 2,
                    "scene_number": 99,
                    "duration_sec": 6,
                    "duration": 14,
                    "visual_prompt": "Canonical visual prompt here",
                    "image_prompt": "Alias prompt",
                    "voiceover_text": "Canonical VO",
                    "narration": "Alias VO",
                    "caption_text": "Canonical Caption",
                    "subtitle": "Alias Caption",
                }
            ],
        },
        run_id="norm_002",
        topic=topic,
        config=cfg,
        cost_usd=0.0,
    )
    sc = normalized["scenes"][0]
    assert normalized["title"] == "Canonical Title #Shorts"
    assert sc["scene_id"] == 2
    assert sc["duration_sec"] == 6
    assert sc["visual_prompt"] == "Canonical visual prompt here"
    assert sc["voiceover_text"] == "Canonical VO"
    assert sc["caption_text"] == "Canonical Caption"


def test_validation_failure_logs_concise_raw_keys_preview(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-free-tier-key-123456")
    cfg = load_channel_config()
    bible = load_character_bible()

    def _bad_json(self, prompt: str, *, response_schema=None, **kwargs):
        return (
            {
                "weird_title": "Oops",
                "scenes": [{"foo": "bar", "baz": 123}],
            },
            0.0,
        )

    monkeypatch.setattr(GeminiClientWrapper, "generate_json", _bad_json)

    with pytest.raises(ValueError, match="top_keys=.*scene_keys="):
        script_writer.run(
            run_id="norm_bad_001",
            topic=_sample_topic(),
            config=cfg,
            bible=bible,
            budget=BudgetGuard(tmp_path, cfg),
            mock=False,
        )


def test_generate_json_passes_structured_response_schema_to_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-free-tier-key-123456")
    cfg = load_channel_config()
    client = GeminiClientWrapper(cfg)

    fake_sdk = MagicMock()
    fake_sdk.models.generate_content.return_value = SimpleNamespace(
        text=json.dumps({"ok": True})
    )

    parsed, cost = client.generate_json(
        "return json",
        response_schema=script_writer.SCRIPT_RESPONSE_SCHEMA,
        client_override=fake_sdk,
    )
    assert parsed == {"ok": True}
    assert cost == 0.0
    call_kwargs = fake_sdk.models.generate_content.call_args.kwargs
    gen_cfg = call_kwargs["config"]
    assert gen_cfg.response_mime_type == "application/json"
    assert gen_cfg.response_schema == script_writer.SCRIPT_RESPONSE_SCHEMA


def test_topic_scout_passes_schema_and_normalizes_aliases(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-free-tier-key-123456")
    cfg = load_channel_config()
    bible = load_character_bible()
    seen: dict = {}

    def _fake_topic_json(self, prompt: str, *, response_schema=None, **kwargs):
        seen["schema"] = response_schema
        return (
            {
                "slug": "night-platform-pt1",
                "title": "सुनसान प्लेटफ़ॉर्म पर कौन खड़ा था?",
                "hook": "रात दो बजे घड़ी उल्टी चलने लगी।",
            },
            0.0,
        )

    monkeypatch.setattr(GeminiClientWrapper, "generate_json", _fake_topic_json)
    res = topic_scout.run(
        run_id="norm_topic_001",
        config=cfg,
        bible=bible,
        topic_history=[],
        budget=BudgetGuard(tmp_path, cfg),
        mock=False,
    )
    assert seen["schema"] == topic_scout.TOPIC_RESPONSE_SCHEMA
    assert res["artifact"].topic_id == "night-platform-pt1"
    assert res["artifact"].title_idea == "सुनसान प्लेटफ़ॉर्म पर कौन खड़ा था?"


def test_make_client_disables_hidden_sdk_retries_and_sets_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COST_MODE", "free")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-free-tier-key-123456")
    cfg = load_channel_config()
    wrapper = GeminiClientWrapper(cfg)

    created: dict = {}

    class FakeClient:
        def __init__(self, *, api_key: str, http_options):
            created["http_options"] = http_options

    import google.genai as genai_mod

    monkeypatch.setattr(genai_mod, "Client", FakeClient)
    wrapper._make_client()
    opts = created["http_options"]
    assert opts.timeout == 60_000
    assert opts.retry_options.attempts == 1
