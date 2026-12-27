"""File-locked run state persistence, topic archive, and upload deduplication registry."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.schemas.artifacts import (
    PIPELINE_STAGES,
    PublishMode,
    RunState,
    RunStatus,
    WorkerRecord,
    WorkerStatus,
    utc_now_iso,
)
from src.utils.config import validate_run_id

STAGE_DISPLAY_NAMES: dict[str, str] = {
    "topic_scout": "Topic & Trend Scout",
    "script_writer": "Script Writer",
    "video_creator": "3D Video & TTS Creator",
    "video_editor": "FFmpeg Video Editor",
    "thumbnail_creator": "Thumbnail Creator",
    "video_publisher": "YouTube Publisher",
}


class RunLockError(RuntimeError):
    """Raised when an overlapping run holds the lock."""


def atomic_write_json(path: Path, data: dict[str, Any] | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


@contextmanager
def pipeline_file_lock(runs_dir: Path, lock_name: str = "pipeline.lock") -> Iterator[Path]:
    """Acquire a non-blocking exclusive flock so overlapping runs cannot collide."""
    locks_dir = runs_dir / ".locks"
    locks_dir.mkdir(parents=True, exist_ok=True)
    lock_path = locks_dir / lock_name
    fh = lock_path.open("a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RunLockError(
                f"Another ShortsFactory AI run is currently active (lock held: {lock_path})."
            ) from exc
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps({"pid": os.getpid(), "acquired_at": utc_now_iso()}) + "\n")
        fh.flush()
        yield lock_path
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


def generate_run_id(runs_dir: Path, tz_name: str = "Asia/Kolkata") -> str:
    today = datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    pattern = re.compile(rf"^{re.escape(today)}_(\d{{3}})$")
    max_seq = 0
    if runs_dir.exists():
        for child in runs_dir.iterdir():
            if not child.is_dir():
                continue
            m = pattern.match(child.name)
            if m:
                max_seq = max(max_seq, int(m.group(1)))
    return f"{today}_{max_seq + 1:03d}"


def build_initial_state(
    run_id: str,
    mode: str,
    publish_mode: PublishMode,
    daily_budget_usd: float,
) -> RunState:
    workers = {
        stage: WorkerRecord(
            stage=stage,
            display_name=STAGE_DISPLAY_NAMES[stage],
            order=idx,
            status=WorkerStatus.IDLE,
        )
        for idx, stage in enumerate(PIPELINE_STAGES)
    }
    return RunState(
        run_id=validate_run_id(run_id),
        mode="live" if mode == "live" else "mock",
        publish_mode=publish_mode,
        status=RunStatus.PENDING,
        daily_budget_usd=daily_budget_usd,
        workers=workers,
    )


def save_run_state(run_dir: Path, state: RunState) -> Path:
    state.updated_at = utc_now_iso()
    state.heartbeat_at = utc_now_iso()
    state.total_estimated_cost_usd = round(
        sum(w.estimated_cost_usd for w in state.workers.values()), 6
    )
    state_path = run_dir / "state.json"
    atomic_write_json(state_path, state.model_dump_json(indent=2) + "\n")
    return state_path


def load_run_state(run_dir: Path) -> RunState:
    state_path = run_dir / "state.json"
    return RunState.model_validate_json(state_path.read_text(encoding="utf-8"))


def list_runs(runs_dir: Path) -> list[RunState]:
    if not runs_dir.exists():
        return []
    items: list[RunState] = []
    for child in sorted(runs_dir.iterdir(), reverse=True):
        if not child.is_dir() or child.name.startswith("."):
            continue
        state_path = child / "state.json"
        if not state_path.exists():
            continue
        try:
            items.append(load_run_state(child))
        except Exception:
            continue
    return items


def normalize_title(title: str) -> str:
    cleaned = re.sub(r"#shorts\b", "", title, flags=re.IGNORECASE)
    cleaned = re.sub(r"[^\w\s\u0900-\u097F]+", " ", cleaned)
    return " ".join(cleaned.lower().split())


def compute_dedupe_hash(video_sha256: str, title: str) -> str:
    raw = f"{video_sha256.strip().lower()}::{normalize_title(title)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class TopicHistoryStore:
    def __init__(self, runs_dir: Path) -> None:
        self.path = runs_dir / "topic_history.json"

    def load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def is_duplicate(self, topic_id: str, title: str) -> bool:
        norm = normalize_title(title)
        for entry in self.load():
            if entry.get("topic_id") == topic_id:
                return True
            if norm and normalize_title(entry.get("title", "")) == norm:
                return True
        return False

    def record(
        self,
        run_id: str,
        topic_id: str,
        title: str,
        series_name: str,
        part: int,
        total_parts: int,
        mock: bool = False,
    ) -> None:
        if mock:
            return
        items = self.load()
        items = [e for e in items if e.get("run_id") != run_id]
        items.append(
            {
                "run_id": run_id,
                "topic_id": topic_id,
                "title": title,
                "series_name": series_name,
                "part": part,
                "total_parts": total_parts,
                "recorded_at": utc_now_iso(),
            }
        )
        atomic_write_json(self.path, items)


class UploadRegistry:
    """Prevents duplicate YouTube uploads using SHA-256 of (video bytes + normalized title)."""

    def __init__(self, runs_dir: Path) -> None:
        self.path = runs_dir / "upload_registry.json"

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def exists(self, dedupe_hash: str) -> dict[str, Any] | None:
        return self.load().get(dedupe_hash)

    def record(
        self,
        dedupe_hash: str,
        run_id: str,
        video_id: str,
        title: str,
        video_url: str | None = None,
    ) -> None:
        data = self.load()
        data[dedupe_hash] = {
            "run_id": run_id,
            "video_id": video_id,
            "title": title,
            "video_url": video_url,
            "uploaded_at": utc_now_iso(),
        }
        atomic_write_json(self.path, data)
