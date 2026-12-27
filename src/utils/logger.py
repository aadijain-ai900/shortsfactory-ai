"""Structured JSONL event logger with secret redaction."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.utils.config import redact_secrets

_LOCK = threading.Lock()


class RunLogger:
    """Append-only structured JSONL logger scoped to a single run directory."""

    def __init__(self, run_dir: Path, run_id: str) -> None:
        self.run_dir = run_dir
        self.run_id = run_id
        self.log_path = run_dir / "logs.jsonl"
        self.run_dir.mkdir(parents=True, exist_ok=True)

    def log(
        self,
        event: str,
        stage: str = "manager",
        level: str = "INFO",
        message: str = "",
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        safe_message = redact_secrets(message)
        safe_data = json.loads(redact_secrets(json.dumps(data or {}, ensure_ascii=False, default=str)))
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "run_id": self.run_id,
            "level": level.upper(),
            "stage": stage,
            "event": event,
            "message": safe_message,
            "data": safe_data,
        }
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with _LOCK:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        return record


def read_logs(run_dir: Path, stage: str | None = None, limit: int = 300) -> list[dict[str, Any]]:
    """Read structured JSONL logs for a run, optionally filtered by stage."""
    log_path = run_dir / "logs.jsonl"
    if not log_path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for raw in log_path.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            item = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if stage and item.get("stage") != stage:
            continue
        entries.append(item)
    return entries[-limit:]
