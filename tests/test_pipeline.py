"""Unit and integration tests for ShortsFactory AI pipeline (mocked APIs, zero spend)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from src.orchestrator.manager import ManagerOrchestrator
from src.orchestrator.retry_policy import call_with_retries
from src.orchestrator.state_machine import (
    RunLockError,
    UploadRegistry,
    compute_dedupe_hash,
    pipeline_file_lock,
)
from src.schemas.artifacts import (
    PIPELINE_STAGES,
    ChannelConfig,
    EditedVideoArtifact,
    PublishMode,
    RunStatus,
    ScriptArtifact,
    SeriesInfo,
    ThumbnailArtifact,
    WorkerStatus,
    YouTubeMetadata,
)
from src.utils.config import load_channel_config, load_character_bible
from src.utils.cost_estimator import BudgetExceededError, BudgetGuard
from src.utils.quota_tracker import QuotaTracker, YouTubeQuotaExceededError
from src.workers import video_publisher


def test_banned_models_rejected() -> None:
    cfg = load_channel_config()
    cfg.models.video_model = "veo-3.1-fast-generate-preview"
    with pytest.raises(ValueError, match="banned/deprecated"):
        cfg.assert_no_banned_models()

    cfg.models.video_model = "gemini-omni-1.2-flash"
    cfg.models.image_model = "imagen-4.0-fast"
    with pytest.raises(ValueError, match="banned/deprecated"):
        cfg.assert_no_banned_models()

    cfg.models.image_model = "gemini-nano-banana-2.1"
    cfg.models.text_model = "gemini-4-argon"
    with pytest.raises(ValueError, match="banned/deprecated"):
        cfg.assert_no_banned_models()


def test_script_schema_validation() -> None:
    valid = ScriptArtifact(
        run_id="2026-12-27_001",
        title="रात की ट्रेन #Shorts",
        series_info=SeriesInfo(series_name="Rat ka Safar", part=1, total_parts=3),
        language="hi",
        target_duration_sec=42,
        hook="रात 1:15 बजे S-7 डिब्बा खाली था।",
        scenes=[
            {
                "scene_id": 2,
                "duration_sec": 7,
                "visual_prompt": "9:16 vertical dark train coach",
                "voiceover_text": "दूसरा दृश्य",
                "voice_style": "whispered tense",
                "caption_text": "1:15 AM",
            },
            {
                "scene_id": 1,
                "duration_sec": 7,
                "visual_prompt": "9:16 vertical dark window reflection",
                "voiceover_text": "पहला दृश्य",
                "voice_style": "slow suspense",
                "caption_text": "डिब्बा खाली था",
            },
        ],
        youtube_metadata=YouTubeMetadata(
            description="Horror story #Shorts",
            tags=["shorts", "hindi horror"],
            contains_synthetic_media=True,
        ),
    )
    # Validator sorts scenes deterministically by scene_id
    assert [s.scene_id for s in valid.scenes] == [1, 2]

    # Scene duration > 15s rejected (gemini-omni-1.2-flash bound)
    with pytest.raises(ValidationError):
        ScriptArtifact(
            run_id="2026-12-27_002",
            title="Too long scene #Shorts",
            series_info=SeriesInfo(series_name="Rat ka Safar", part=1, total_parts=3),
            target_duration_sec=42,
            hook="Hook line here",
            scenes=[
                {
                    "scene_id": 1,
                    "duration_sec": 20,
                    "visual_prompt": "9:16 vertical dark corridor",
                    "voiceover_text": "Too long",
                    "caption_text": "Too long",
                }
            ],
            youtube_metadata=YouTubeMetadata(description="Test"),
        )


def test_file_lock_prevents_overlapping_runs(tmp_path: Path) -> None:
    with pipeline_file_lock(tmp_path):
        with pytest.raises(RunLockError):
            with pipeline_file_lock(tmp_path):
                pass
    # After exit, lock is released cleanly
    with pipeline_file_lock(tmp_path):
        assert (tmp_path / ".locks" / "pipeline.lock").exists()


def test_budget_cap_halts_before_overspend(tmp_path: Path) -> None:
    cfg = load_channel_config()
    cfg.channel.daily_budget_usd = 0.50
    guard = BudgetGuard(tmp_path, cfg)
    guard.record_spend(0.45, run_id="r1", stage="video_creator", mock=False)
    assert guard.can_afford(0.04, mock=False) is True
    assert guard.can_afford(0.10, mock=False) is False
    with pytest.raises(BudgetExceededError):
        guard.assert_can_afford(0.10, reason="extra clip", mock=False)


def test_retry_policy_exponential_backoff_and_terminal_stop() -> None:
    sleeps: list[float] = []
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise TimeoutError("temporary 503 timeout")
        return "ok"

    val, attempts = call_with_retries(flaky, max_attempts=3, base_delay_sec=1.0, sleep_fn=sleeps.append)
    assert val == "ok"
    assert attempts == 3
    assert sleeps == [1.0, 2.0]

    # Terminal quota error must NOT be retried
    q_calls = {"n": 0}

    def quota_fail():
        q_calls["n"] += 1
        raise YouTubeQuotaExceededError("quotaExceeded")

    with pytest.raises(YouTubeQuotaExceededError):
        call_with_retries(quota_fail, max_attempts=3, base_delay_sec=1.0, sleep_fn=sleeps.append)
    assert q_calls["n"] == 1


def test_line_wise_mock_pipeline_and_retry_from_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_channel_config()
    bible = load_character_bible()
    mgr = ManagerOrchestrator(config=cfg, bible=bible, runs_dir=tmp_path)

    state = mgr.run(mock=True, run_id="test_mock_001", publish_mode=PublishMode.DRY_RUN, auto_approve=True)
    assert state.status == RunStatus.PASSED
    assert state.total_estimated_cost_usd == 0.0
    for stage in PIPELINE_STAGES:
        assert state.workers[stage].status == WorkerStatus.PASSED
        assert state.workers[stage].qa_report is not None
        assert state.workers[stage].qa_report.passed is True

    # Verify line-wise artifacts exist
    run_dir = tmp_path / "test_mock_001"
    assert (run_dir / "final_short.mp4").exists()
    assert (run_dir / "thumbnail.png").exists()
    payload = json.loads((run_dir / "youtube_upload_payload.json").read_text(encoding="utf-8"))
    assert payload["body"]["status"]["containsSyntheticMedia"] is True
    assert "#shorts" in payload["body"]["snippet"]["title"].lower()

    # Verify --from-stage retry does NOT re-run earlier stages (attempts stay unchanged)
    orig_script_attempts = state.workers["script_writer"].attempts
    orig_video_attempts = state.workers["video_creator"].attempts
    resumed = mgr.run(
        mock=True,
        run_id="test_mock_001",
        from_stage="video_publisher",
        publish_mode=PublishMode.DRY_RUN,
        auto_approve=True,
    )
    assert resumed.status == RunStatus.PASSED
    assert resumed.workers["script_writer"].attempts == orig_script_attempts
    assert resumed.workers["video_creator"].attempts == orig_video_attempts
    assert resumed.workers["video_publisher"].attempts == 2


def test_private_review_pauses_before_stage_5_on_live_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Confirm: live PRIVATE_REVIEW pauses with waiting_approval before video_publisher."""
    cfg = load_channel_config()
    bible = load_character_bible()
    mgr = ManagerOrchestrator(config=cfg, bible=bible, runs_dir=tmp_path)

    # First run mock up through thumbnail_creator so upstream artifacts exist
    mgr.run(mock=True, run_id="live_gate_001", publish_mode=PublishMode.PRIVATE_REVIEW, auto_approve=False)

    # Resume at video_publisher in live mode without Boss approval -> MUST pause
    gated = mgr.run(
        mock=False,
        run_id="live_gate_001",
        from_stage="video_publisher",
        publish_mode=PublishMode.PRIVATE_REVIEW,
        auto_approve=False,
    )
    assert gated.status == RunStatus.WAITING_APPROVAL
    assert gated.workers["video_publisher"].status == WorkerStatus.WAITING_APPROVAL


def test_youtube_quota_exceeded_terminal_stop_and_dedupe(tmp_path: Path) -> None:
    cfg = load_channel_config()
    bible = load_character_bible()
    mgr = ManagerOrchestrator(config=cfg, bible=bible, runs_dir=tmp_path)
    state = mgr.run(mock=True, run_id="yt_test_001", publish_mode=PublishMode.DRY_RUN, auto_approve=True)
    run_dir = tmp_path / "yt_test_001"

    script = ScriptArtifact.model_validate_json((run_dir / "script_writer_output.json").read_text(encoding="utf-8"))
    edited = EditedVideoArtifact.model_validate_json((run_dir / "video_editor_output.json").read_text(encoding="utf-8"))
    thumb = ThumbnailArtifact.model_validate_json((run_dir / "thumbnail_creator_output.json").read_text(encoding="utf-8"))

    # Simulate HTTP 403 quotaExceeded
    class FakeResp:
        status = 403

    class FakeHttpError(Exception):
        resp = FakeResp()
        content = json.dumps(
            {"error": {"errors": [{"reason": "quotaExceeded", "message": "Quota exceeded"}]}}
        ).encode("utf-8")

    fake_yt = MagicMock()
    fake_insert_req = MagicMock()
    fake_insert_req.next_chunk.side_effect = FakeHttpError("403 quotaExceeded")
    fake_yt.videos.return_value.insert.return_value = fake_insert_req

    quota = QuotaTracker(tmp_path, cfg.youtube)
    uploads = UploadRegistry(tmp_path)
    with pytest.raises(YouTubeQuotaExceededError):
        video_publisher.run(
            run_id="yt_test_001",
            script=script,
            edited_video=edited,
            thumbnail=thumb,
            config=cfg,
            run_dir=run_dir,
            publish_mode=PublishMode.PRIVATE_REVIEW,
            quota=quota,
            uploads=uploads,
            mock=False,
            youtube_client_override=fake_yt,
        )
    assert quota.load().quota_exceeded_until_pt_midnight is True

    # Verify duplicate upload protection
    dedupe = compute_dedupe_hash(edited.video_sha256, script.title)
    uploads.record(dedupe, run_id="yt_test_001", video_id="abc123", title=script.title)
    with pytest.raises(RuntimeError, match="Duplicate Short upload blocked"):
        video_publisher.run(
            run_id="yt_test_002",
            script=script,
            edited_video=edited,
            thumbnail=thumb,
            config=cfg,
            run_dir=run_dir,
            publish_mode=PublishMode.PRIVATE_REVIEW,
            quota=QuotaTracker(tmp_path / "fresh_quota", cfg.youtube),
            uploads=uploads,
            mock=False,
            youtube_client_override=MagicMock(),
        )
