"""Stage 5: YouTube Data API v3 Publisher (2026 quota & compliance rules)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from src.orchestrator.state_machine import UploadRegistry, compute_dedupe_hash
from src.schemas.artifacts import (
    ChannelConfig,
    EditedVideoArtifact,
    PublishArtifact,
    PublishMode,
    ScriptArtifact,
    ThumbnailArtifact,
)
from src.utils.quota_tracker import (
    QuotaTracker,
    YouTubeQuotaExceededError,
    is_http_429_error,
    is_youtube_quota_exceeded_error,
)


def _ensure_shorts_tag(title: str, description: str) -> tuple[str, str]:
    has_tag = "#shorts" in title.lower() or "#shorts" in description.lower()
    if not has_tag:
        if len(title) <= 91:
            title = f"{title.strip()} #Shorts"
        else:
            description = f"{description.strip()}\n#Shorts"
    return title[:100], description


def _resolve_privacy(publish_mode: PublishMode, scheduled_publish_at: str | None) -> tuple[str, str | None]:
    if publish_mode == PublishMode.PUBLIC:
        return "public", None
    if publish_mode == PublishMode.SCHEDULED:
        return "private", scheduled_publish_at
    # DRY_RUN and PRIVATE_REVIEW both keep video private
    return "private", None


def build_youtube_payload(
    script: ScriptArtifact,
    config: ChannelConfig,
    publish_mode: PublishMode,
    scheduled_publish_at: str | None = None,
    attributions: list[str] | None = None,
) -> dict[str, Any]:
    title, description = _ensure_shorts_tag(script.title, script.youtube_metadata.description)
    clean_attrs = [a.strip() for a in (attributions or []) if a and a.strip()]
    if clean_attrs:
        credits_block = "Credits:\n" + "\n".join(dict.fromkeys(clean_attrs))
        if credits_block not in description:
            description = f"{description.rstrip()}\n\n{credits_block}"
    privacy_status, publish_at = _resolve_privacy(publish_mode, scheduled_publish_at)
    status_block: dict[str, Any] = {
        "privacyStatus": privacy_status,
        "selfDeclaredMadeForKids": config.youtube.made_for_kids,
        "containsSyntheticMedia": True,  # Mandatory AI-generated disclosure
    }
    if publish_at:
        status_block["publishAt"] = publish_at
    return {
        "snippet": {
            "title": title,
            "description": description,
            "tags": script.youtube_metadata.tags,
            "categoryId": script.youtube_metadata.category_id or config.channel.category_id,
        },
        "status": status_block,
    }


def _build_youtube_client():
    """Build authenticated YouTube Data API v3 client strictly from env vars."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    scopes = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
    token_json_str = os.environ.get("YOUTUBE_TOKEN_JSON", "").strip()
    if token_json_str:
        info = json.loads(token_json_str)
        creds = Credentials.from_authorized_user_info(info, scopes=scopes)
    else:
        cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
        csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
        rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
        if not (cid and csec and rtok):
            raise RuntimeError(
                "Missing YouTube OAuth env vars. Set YOUTUBE_TOKEN_JSON or "
                "YOUTUBE_CLIENT_ID + YOUTUBE_CLIENT_SECRET + YOUTUBE_REFRESH_TOKEN."
            )
        creds = Credentials(
            token=None,
            refresh_token=rtok,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=cid,
            client_secret=csec,
            scopes=scopes,
        )
    if not creds.valid:
        creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def _wait_for_processing(youtube_client: Any, video_id: str, config: ChannelConfig) -> bool:
    for _ in range(config.youtube.processing_max_polls):
        resp = youtube_client.videos().list(part="processingDetails", id=video_id).execute()
        items = resp.get("items", [])
        if items:
            proc = items[0].get("processingDetails", {})
            status = proc.get("processingStatus")
            if status == "succeeded":
                return True
            if status == "failed":
                return False
        time.sleep(config.youtube.processing_poll_interval_sec)
    return False


def run(
    *,
    run_id: str,
    script: ScriptArtifact,
    edited_video: EditedVideoArtifact,
    thumbnail: ThumbnailArtifact,
    config: ChannelConfig,
    run_dir: Path,
    publish_mode: PublishMode,
    quota: QuotaTracker,
    uploads: UploadRegistry,
    scheduled_publish_at: str | None = None,
    attributions: list[str] | None = None,
    mock: bool = True,
    youtube_client_override: Any | None = None,
) -> dict[str, Any]:
    payload = build_youtube_payload(
        script,
        config,
        publish_mode,
        scheduled_publish_at,
        attributions=attributions,
    )
    title = payload["snippet"]["title"]
    dedupe_hash = compute_dedupe_hash(edited_video.video_sha256, title)

    # Duplicate upload protection
    existing = uploads.exists(dedupe_hash)
    if existing and not mock:
        raise RuntimeError(
            f"Duplicate Short upload blocked! Hash {dedupe_hash[:12]} already uploaded "
            f"as video_id={existing.get('video_id')} (run={existing.get('run_id')})."
        )

    payload_path = run_dir / "youtube_upload_payload.json"
    full_payload_doc = {
        "run_id": run_id,
        "mode": publish_mode.value,
        "dry_run": mock or publish_mode == PublishMode.DRY_RUN,
        "video_path": edited_video.output_video_path,
        "video_sha256": edited_video.video_sha256,
        "dedupe_hash": dedupe_hash,
        "thumbnail_path": thumbnail.thumbnail_path,
        "hero_frame_fallback_timestamp_sec": thumbnail.hero_frame_timestamp_sec,
        "chunk_size_bytes": config.youtube.resumable_chunk_size_bytes,
        "attributions": list(dict.fromkeys(attributions or [])),
        "body": payload,
    }
    payload_path.write_text(
        json.dumps(full_payload_doc, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    if mock or publish_mode == PublishMode.DRY_RUN:
        artifact = PublishArtifact(
            run_id=run_id,
            mode=publish_mode,
            dry_run=True,
            payload_path=str(payload_path),
            dedupe_hash=dedupe_hash,
            video_id=f"DRY_RUN_{run_id}",
            video_url=None,
            privacy_status=payload["status"]["privacyStatus"],
            publish_at=payload["status"].get("publishAt"),
            contains_synthetic_media=payload["status"]["containsSyntheticMedia"],
            thumbnail_uploaded=False,
            thumbnail_fallback_timestamp_sec=thumbnail.hero_frame_timestamp_sec,
            warnings=["Dry run simulated — no YouTube API upload executed."],
            estimated_cost_usd=0.0,
        )
        return {
            "artifact": artifact,
            "prompt": f"YouTube Data API v3 upload ({publish_mode.value}, DRY_RUN=true)",
            "files": [str(payload_path)],
            "cost_usd": 0.0,
        }

    # Live upload path — check separate 100-call/day videos.insert bucket
    quota.assert_can_upload_video(mock=False)
    youtube = youtube_client_override or _build_youtube_client()

    from googleapiclient.http import MediaFileUpload

    media = MediaFileUpload(
        edited_video.output_video_path,
        mimetype="video/mp4",
        chunksize=config.youtube.resumable_chunk_size_bytes,  # 256 KB
        resumable=True,
    )
    request = youtube.videos().insert(part="snippet,status", body=payload, media_body=media)

    response = None
    try:
        while response is None:
            _, response = request.next_chunk()
    except Exception as exc:
        if is_youtube_quota_exceeded_error(exc):
            quota.mark_quota_exceeded("quotaExceeded")
            raise YouTubeQuotaExceededError(
                "YouTube Data API returned HTTP 403 quotaExceeded during videos.insert. "
                "Halting cleanly until midnight America/Los_Angeles (PT)."
            ) from exc
        if is_http_429_error(exc):
            raise RuntimeError(
                "YouTube Data API returned HTTP 429 rate limit. Refusing blind retry."
            ) from exc
        raise

    video_id = response["id"]
    video_url = f"https://youtube.com/shorts/{video_id}"
    quota.record_video_insert(1, mock=False)
    uploads.record(dedupe_hash, run_id=run_id, video_id=video_id, title=title, video_url=video_url)

    warnings: list[str] = []
    thumb_uploaded = False
    fallback_ts: float | None = None

    # Call thumbnails.set ONLY after processing completes (50 units from default 10,000 pool)
    if quota.can_consume_default_pool(config.youtube.thumbnails_set_cost_units, mock=False):
        processed = _wait_for_processing(youtube, video_id, config)
        if processed:
            try:
                thumb_media = MediaFileUpload(thumbnail.thumbnail_path, mimetype="image/png", resumable=False)
                youtube.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
                quota.record_default_pool_units(config.youtube.thumbnails_set_cost_units, mock=False)
                thumb_uploaded = True
            except Exception as exc:
                if is_youtube_quota_exceeded_error(exc):
                    quota.mark_quota_exceeded("quotaExceeded_thumbnail")
                fallback_ts = thumbnail.hero_frame_timestamp_sec
                warnings.append(
                    f"Custom thumbnail upload rejected ({type(exc).__name__}); "
                    f"use hero-frame fallback at {fallback_ts:.2f}s."
                )
        else:
            fallback_ts = thumbnail.hero_frame_timestamp_sec
            warnings.append(
                f"Video processing did not finish in time for thumbnails.set; "
                f"hero-frame fallback saved at {fallback_ts:.2f}s."
            )
    else:
        fallback_ts = thumbnail.hero_frame_timestamp_sec
        warnings.append("Insufficient default quota pool (50 units) for thumbnails.set.")

    artifact = PublishArtifact(
        run_id=run_id,
        mode=publish_mode,
        dry_run=False,
        payload_path=str(payload_path),
        dedupe_hash=dedupe_hash,
        video_id=video_id,
        video_url=video_url,
        privacy_status=payload["status"]["privacyStatus"],
        publish_at=payload["status"].get("publishAt"),
        contains_synthetic_media=True,
        thumbnail_uploaded=thumb_uploaded,
        thumbnail_fallback_timestamp_sec=fallback_ts,
        warnings=warnings,
        estimated_cost_usd=0.0,
    )
    return {
        "artifact": artifact,
        "prompt": f"YouTube Data API v3 resumable videos.insert (256 KB chunks, mode={publish_mode.value})",
        "files": [str(payload_path)],
        "cost_usd": 0.0,
    }
