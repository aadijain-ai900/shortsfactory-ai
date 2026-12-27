"""YouTube Data API v3 (2026 rules) quota bucket tracker.

Tracks:
- videos.insert: separate 100-call/day bucket
- default pool: 10,000 units/day (e.g., thumbnails.set = 50 units)
Resets automatically at midnight America/Los_Angeles (PT).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from src.schemas.artifacts import QuotaState, YouTubeSettings, utc_now_iso


class YouTubeQuotaExceededError(RuntimeError):
    """Terminal error when HTTP 403 reason=quotaExceeded or local daily bucket is exhausted."""


class QuotaTracker:
    def __init__(self, runs_dir: Path, settings: YouTubeSettings) -> None:
        self.runs_dir = runs_dir
        self.settings = settings
        self.path = runs_dir / "youtube_quota.json"
        self.tz = ZoneInfo(settings.quota_reset_timezone)

    def current_pt_date(self) -> str:
        return datetime.now(self.tz).strftime("%Y-%m-%d")

    def load(self) -> QuotaState:
        pt_today = self.current_pt_date()
        if not self.path.exists():
            return QuotaState(
                pt_date=pt_today,
                videos_insert_limit=self.settings.insert_daily_bucket_limit,
                default_pool_limit=self.settings.default_pool_daily_limit,
            )
        try:
            state = QuotaState.model_validate_json(self.path.read_text(encoding="utf-8"))
        except Exception:
            state = QuotaState(
                pt_date=pt_today,
                videos_insert_limit=self.settings.insert_daily_bucket_limit,
                default_pool_limit=self.settings.default_pool_daily_limit,
            )
        if state.pt_date != pt_today:
            state = QuotaState(
                pt_date=pt_today,
                videos_insert_limit=self.settings.insert_daily_bucket_limit,
                default_pool_limit=self.settings.default_pool_daily_limit,
            )
            self.save(state)
        return state

    def save(self, state: QuotaState) -> None:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        state.updated_at = utc_now_iso()
        self.path.write_text(state.model_dump_json(indent=2) + "\n", encoding="utf-8")

    def assert_can_upload_video(self, mock: bool = False) -> None:
        if mock:
            return
        state = self.load()
        if state.quota_exceeded_until_pt_midnight:
            raise YouTubeQuotaExceededError(
                f"YouTube quotaExceeded active until midnight PT ({state.pt_date} rollover). "
                f"Last reason: {state.last_error_reason}"
            )
        if state.videos_insert_used >= state.videos_insert_limit:
            raise YouTubeQuotaExceededError(
                f"YouTube videos.insert daily bucket exhausted "
                f"({state.videos_insert_used}/{state.videos_insert_limit})."
            )

    def record_video_insert(self, count: int = 1, mock: bool = False) -> QuotaState:
        state = self.load()
        if not mock:
            state.videos_insert_used += count
            self.save(state)
        return state

    def can_consume_default_pool(self, units: int, mock: bool = False) -> bool:
        if mock:
            return True
        state = self.load()
        if state.quota_exceeded_until_pt_midnight:
            return False
        return (state.default_pool_used + units) <= state.default_pool_limit

    def record_default_pool_units(self, units: int, mock: bool = False) -> QuotaState:
        state = self.load()
        if not mock:
            state.default_pool_used += units
            self.save(state)
        return state

    def mark_quota_exceeded(self, reason: str = "quotaExceeded") -> QuotaState:
        state = self.load()
        state.quota_exceeded_until_pt_midnight = True
        state.last_error_reason = reason
        self.save(state)
        return state


def is_youtube_quota_exceeded_error(exc: Exception) -> bool:
    """Detect HTTP 403 reason == 'quotaExceeded' from googleapiclient HttpError or dicts."""
    resp = getattr(exc, "resp", None)
    status = getattr(resp, "status", None)
    if status == 403:
        content = getattr(exc, "content", b"")
        if isinstance(content, bytes):
            content_str = content.decode("utf-8", errors="ignore")
        else:
            content_str = str(content)
        try:
            payload = json.loads(content_str)
            errors = payload.get("error", {}).get("errors", [])
            if any(err.get("reason") == "quotaExceeded" for err in errors):
                return True
        except Exception:
            if "quotaExceeded" in content_str:
                return True
    msg = str(exc)
    return "quotaExceeded" in msg and ("403" in msg or "quota" in msg.lower())


def is_http_429_error(exc: Exception) -> bool:
    resp = getattr(exc, "resp", None)
    status = getattr(resp, "status", None)
    return status == 429 or "HTTP Error 429" in str(exc) or "rateLimitExceeded" in str(exc)
