"""Support Gate: QA Critic Agent validating every line-wise worker handoff."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.orchestrator.state_machine import TopicHistoryStore, UploadRegistry
from src.schemas.artifacts import (
    ChannelConfig,
    EditedVideoArtifact,
    PublishArtifact,
    QACheckItem,
    QAReport,
    ScriptArtifact,
    ThumbnailArtifact,
    TopicProposal,
    VideoAndAudioArtifact,
)
from src.utils.config import SECRET_ENV_VARS
import os

BANNED_POLICY_TERMS = (
    "self-harm",
    "suicide tutorial",
    "graphic decapitation",
    "hate speech",
    "pirated",
)


def _check_no_leaked_secrets(obj: Any) -> QACheckItem:
    raw = json.dumps(obj.model_dump(mode="json") if hasattr(obj, "model_dump") else obj, ensure_ascii=False)
    for var in SECRET_ENV_VARS:
        val = os.environ.get(var, "").strip()
        if val and len(val) >= 8 and val in raw:
            return QACheckItem(
                name="secret_leak_check",
                passed=False,
                detail=f"Detected leaked secret from env var '{var}' in output artifact.",
                severity="blocking",
            )
    return QACheckItem(name="secret_leak_check", passed=True, detail="No secrets leaked in artifact.")


def evaluate_stage(
    *,
    stage: str,
    artifact: Any,
    config: ChannelConfig,
    runs_dir: Path,
    topic_store: TopicHistoryStore,
    upload_registry: UploadRegistry,
    mock: bool = True,
) -> QAReport:
    checks: list[QACheckItem] = [_check_no_leaked_secrets(artifact)]
    run_id = getattr(artifact, "run_id", "unknown")

    if stage == "topic_scout":
        assert isinstance(artifact, TopicProposal)
        dup = (not mock) and topic_store.is_duplicate(
            artifact.topic_id,
            artifact.title_idea,
            premise=artifact.hook_angle,
            days=config.channel.topic_dedup_days,
        )
        checks.append(
            QACheckItem(
                name="no_repeat_topic",
                passed=not dup,
                detail="Unique topic (60-day window)." if not dup else f"Duplicate topic/premise '{artifact.topic_id}' found within {config.channel.topic_dedup_days}-day archive.",
            )
        )
        checks.append(
            QACheckItem(
                name="series_bounds",
                passed=1 <= artifact.series_info.part <= artifact.series_info.total_parts,
                detail=f"Part {artifact.series_info.part}/{artifact.series_info.total_parts}",
            )
        )

    elif stage == "script_writer":
        assert isinstance(artifact, ScriptArtifact)
        total = artifact.total_scene_duration_sec
        in_range = config.channel.min_duration_sec <= total <= config.channel.max_duration_sec
        checks.append(
            QACheckItem(
                name="duration_range",
                passed=in_range,
                detail=f"Total scene duration {total}s (allowed {config.channel.min_duration_sec}-{config.channel.max_duration_sec}s).",
            )
        )
        has_shorts = "#shorts" in artifact.title.lower() or "#shorts" in artifact.youtube_metadata.description.lower()
        checks.append(
            QACheckItem(
                name="shorts_hashtag",
                passed=has_shorts,
                detail="#Shorts present in title/description." if has_shorts else "Missing #Shorts tag.",
            )
        )
        checks.append(
            QACheckItem(
                name="synthetic_media_flag",
                passed=artifact.youtube_metadata.contains_synthetic_media is True,
                detail="contains_synthetic_media must be True.",
            )
        )
        inline_dir = any(
            bool(re.search(r"\[(whisper|scream|pause|slow|tense|music|sfx)", s.voiceover_text, flags=re.IGNORECASE))
            for s in artifact.scenes
        )
        checks.append(
            QACheckItem(
                name="tts_metadata_separation",
                passed=not inline_dir,
                detail="Style directions kept separate from voiceover_text."
                if not inline_dir
                else "Detected inline style tags inside voiceover_text; move them to voice_style.",
                severity="warning",
            )
        )
        combined_text = (artifact.title + " " + " ".join(s.voiceover_text for s in artifact.scenes)).lower()
        policy_hit = next((t for t in BANNED_POLICY_TERMS if t in combined_text), None)
        checks.append(
            QACheckItem(
                name="policy_risk",
                passed=policy_hit is None,
                detail="Clean policy check." if policy_hit is None else f"Flagged term: {policy_hit}",
            )
        )

    elif stage == "video_creator":
        assert isinstance(artifact, VideoAndAudioArtifact)
        missing = [c.path for c in artifact.clips if not Path(c.path).exists() or Path(c.path).stat().st_size == 0]
        checks.append(
            QACheckItem(
                name="clips_exist",
                passed=len(missing) == 0,
                detail=f"{len(artifact.clips)} clips present." if not missing else f"Missing/empty clips: {missing}",
            )
        )
        vertical_ok = all(c.height > c.width for c in artifact.clips)
        checks.append(
            QACheckItem(
                name="vertical_aspect_ratio",
                passed=vertical_ok,
                detail="All clips vertical 9:16." if vertical_ok else "One or more clips are not vertical.",
            )
        )
        vo_ok = Path(artifact.voiceover_path).exists() and artifact.voiceover_duration_sec > 0
        checks.append(
            QACheckItem(
                name="voiceover_present",
                passed=vo_ok,
                detail=f"Voiceover {artifact.voiceover_duration_sec:.2f}s ready." if vo_ok else "Voiceover file missing.",
            )
        )
        clip_total = sum(c.duration_sec for c in artifact.clips)
        drift = abs(clip_total - artifact.voiceover_duration_sec)
        sync_ok = drift <= 1.5
        checks.append(
            QACheckItem(
                name="audio_video_sync",
                passed=sync_ok,
                detail=f"Clips {clip_total:.2f}s vs VO {artifact.voiceover_duration_sec:.2f}s (drift {drift:.2f}s).",
            )
        )
        if config.is_free_mode:
            checks.append(
                QACheckItem(
                    name="zero_cost_guard",
                    passed=artifact.estimated_cost_usd == 0.0,
                    detail=f"Estimated cost ${artifact.estimated_cost_usd:.4f} (must be $0.00 in free mode).",
                )
            )
        if (not mock) and config.animation.strict_genuine_animation:
            banned_hits = [
                c.model_used
                for c in artifact.clips
                if any(tok in c.model_used.lower() for tok in ("photo-kenburns", "unsplash", "pixabay", "pexels", "(mock)"))
            ]
            checks.append(
                QACheckItem(
                    name="genuine_animation_only",
                    passed=len(banned_hits) == 0,
                    detail=f"Animation engine verified: {artifact.animation_engine_used}"
                    if not banned_hits
                    else f"Banned photo-zoom/mock providers detected in strict live mode: {banned_hits}",
                )
            )

    elif stage == "video_editor":
        assert isinstance(artifact, EditedVideoArtifact)
        exists = Path(artifact.output_video_path).exists() and artifact.file_size_bytes > 0
        checks.append(QACheckItem(name="output_mp4_exists", passed=exists, detail=f"{artifact.file_size_bytes} bytes"))
        res_ok = artifact.width == config.channel.width and artifact.height == config.channel.height
        checks.append(
            QACheckItem(
                name="shorts_resolution",
                passed=res_ok,
                detail=f"{artifact.width}x{artifact.height} (expected {config.channel.width}x{config.channel.height})",
            )
        )
        checks.append(
            QACheckItem(
                name="audio_stream_present",
                passed=artifact.has_audio,
                detail="AAC audio stream present." if artifact.has_audio else "Output video has no audio stream!",
            )
        )
        dur_ok = 30.0 <= artifact.duration_sec <= 60.0
        checks.append(
            QACheckItem(
                name="final_duration",
                passed=dur_ok,
                detail=f"{artifact.duration_sec:.2f}s (allowed 30.0-60.0s Shorts limit)",
            )
        )
        if artifact.video_duration_sec is not None and artifact.audio_duration_sec is not None and artifact.has_audio:
            av_diff = abs(artifact.video_duration_sec - artifact.audio_duration_sec)
            checks.append(
                QACheckItem(
                    name="av_stream_sync",
                    passed=av_diff < 0.5,
                    detail=f"video={artifact.video_duration_sec:.2f}s vs audio={artifact.audio_duration_sec:.2f}s (diff={av_diff:.2f}s, max 0.50s)",
                )
            )
        if artifact.mean_volume_db is not None:
            non_silent = artifact.mean_volume_db > -40.0
            checks.append(
                QACheckItem(
                    name="non_silent_audio",
                    passed=non_silent,
                    detail=f"volumedetect mean={artifact.mean_volume_db:.1f} dB (min > -40.0 dB), max={artifact.max_volume_db}",
                    severity="blocking" if not mock else "warning",
                )
            )
        if artifact.motion_delta_mean is not None:
            threshold = float(config.animation.min_motion_delta)
            motion_ok = artifact.motion_delta_mean >= threshold
            checks.append(
                QACheckItem(
                    name="anti_slideshow_motion_delta",
                    passed=motion_ok,
                    detail=f"motion_delta_mean={artifact.motion_delta_mean:.3f} (min >= {threshold:.2f})",
                    severity="blocking" if (not mock and config.animation.strict_genuine_animation) else "warning",
                )
            )
        if config.channel.language in ("hi", "hi-en"):
            font_ok = bool(artifact.font_used and Path(artifact.font_used).exists())
            checks.append(
                QACheckItem(
                    name="devanagari_font_rendering",
                    passed=font_ok,
                    detail=f"Font used: {artifact.font_used}" if font_ok else "Missing Devanagari-capable font!",
                )
            )
        if config.is_free_mode:
            checks.append(
                QACheckItem(
                    name="editor_zero_cost",
                    passed=artifact.estimated_cost_usd == 0.0,
                    detail=f"Editor spend ${artifact.estimated_cost_usd:.4f} (must be $0.00)",
                )
            )
        if artifact.measured_lufs is not None:
            lufs_ok = -20.0 <= artifact.measured_lufs <= -9.0
            checks.append(
                QACheckItem(
                    name="loudness_range",
                    passed=lufs_ok,
                    detail=f"Measured {artifact.measured_lufs:.1f} LUFS (target {config.media.target_lufs} LUFS)",
                    severity="warning",
                )
            )

    elif stage == "thumbnail_creator":
        assert isinstance(artifact, ThumbnailArtifact)
        exists = Path(artifact.thumbnail_path).exists() and Path(artifact.thumbnail_path).stat().st_size > 0
        checks.append(QACheckItem(name="thumbnail_exists", passed=exists, detail=artifact.thumbnail_path))
        checks.append(
            QACheckItem(
                name="thumbnail_readability",
                passed=artifact.readability_passed,
                detail=f"Readability score {artifact.readability_score:.3f} (min 0.45)",
                severity="warning",
            )
        )
        hero_ok = bool(artifact.hero_frame_path and Path(artifact.hero_frame_path).exists())
        checks.append(
            QACheckItem(
                name="hero_frame_fallback",
                passed=hero_ok,
                detail=f"Hero frame at {artifact.hero_frame_timestamp_sec:.2f}s",
            )
        )

    elif stage == "video_publisher":
        assert isinstance(artifact, PublishArtifact)
        checks.append(
            QACheckItem(
                name="synthetic_media_disclosure",
                passed=artifact.contains_synthetic_media is True,
                detail="status.containsSyntheticMedia=true verified.",
            )
        )
        payload_ok = Path(artifact.payload_path).exists()
        checks.append(
            QACheckItem(
                name="upload_payload_saved",
                passed=payload_ok,
                detail=artifact.payload_path,
            )
        )

    blocking = [c.detail for c in checks if not c.passed and c.severity == "blocking"]
    warnings = [c.detail for c in checks if not c.passed and c.severity == "warning"]
    return QAReport(
        run_id=run_id,
        stage=stage,
        passed=len(blocking) == 0,
        checks=checks,
        blocking_issues=blocking,
        warnings=warnings,
    )
