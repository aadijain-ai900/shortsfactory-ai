"""Retry policy distinguishing transient errors from terminal budget/quota halts."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from src.utils.cost_estimator import BudgetExceededError
from src.utils.quota_tracker import (
    YouTubeQuotaExceededError,
    is_http_429_error,
    is_youtube_quota_exceeded_error,
)

T = TypeVar("T")


class AbortRequestedError(RuntimeError):
    """Raised when the Boss cancels/aborts an active run."""


class PausedByBossError(RuntimeError):
    """Raised when the Boss pauses an active run between stages."""


def is_terminal_error(exc: Exception) -> bool:
    """Return True for errors that MUST NOT be retried blindly."""
    from pydantic import ValidationError

    from src.workers.gemini_client import (
        GeminiFreeTierRateLimitError,
        GeminiTransientError,
    )

    return isinstance(
        exc,
        (
            BudgetExceededError,
            YouTubeQuotaExceededError,
            GeminiFreeTierRateLimitError,
            GeminiTransientError,
            AbortRequestedError,
            PausedByBossError,
            PermissionError,
            ValidationError,
            ValueError,
        ),
    ) or is_youtube_quota_exceeded_error(exc) or is_http_429_error(exc)


def is_transient_error(exc: Exception) -> bool:
    if is_terminal_error(exc):
        return False
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    resp = getattr(exc, "resp", None)
    status = getattr(resp, "status", None)
    if status is not None and 500 <= int(status) < 600:
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "500",
            "502",
            "503",
            "504",
            "deadline_exceeded",
            "deadline expired",
            "unavailable",
            "timed out",
            "timeout",
            "temporarily unavailable",
            "connection reset",
            "internal error",
        )
    )


def call_with_retries(
    fn: Callable[[], T],
    max_attempts: int = 3,
    base_delay_sec: float = 1.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[T, int]:
    """Execute fn with exponential backoff for transient errors only.

    Returns (result, attempts_used).
    """
    attempts = 0
    last_exc: Exception | None = None
    while attempts < max(max_attempts, 1):
        attempts += 1
        try:
            return fn(), attempts
        except Exception as exc:
            last_exc = exc
            if is_terminal_error(exc) or not is_transient_error(exc) or attempts >= max_attempts:
                raise
            delay = base_delay_sec * (2 ** (attempts - 1))
            sleep_fn(delay)
    assert last_exc is not None
    raise last_exc
