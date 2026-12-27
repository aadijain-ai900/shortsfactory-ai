"""FastAPI Boss Control Center Server (binds 0.0.0.0:${PORT:-8787} for Antigravity Previews)."""

from __future__ import annotations

import argparse
import json
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.orchestrator.manager import ManagerOrchestrator
from src.orchestrator.state_machine import (
    TopicHistoryStore,
    list_runs,
    load_run_state,
    save_run_state,
)
from src.schemas.artifacts import PIPELINE_STAGES, PublishMode, ScriptArtifact, WorkerStatus
from src.utils.config import (
    env_presence_summary,
    get_runs_dir,
    load_channel_config,
    load_character_bible,
    validate_run_id,
)
from src.utils.cost_estimator import BudgetGuard
from src.utils.logger import read_logs
from src.utils.quota_tracker import QuotaTracker

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="ShortsFactory AI — Boss Control Center", version="1.0.0")
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_ACTIVE_THREAD_LOCK = threading.Lock()
_ACTIVE_RUN_ID: str | None = None


class StartRunRequest(BaseModel):
    mock: bool = True
    publish_mode: PublishMode | None = None
    auto_approve: bool | None = None
    run_id: str | None = None
    scheduled_publish_at: str | None = None


class RetryStageRequest(BaseModel):
    from_stage: str
    mock: bool | None = None
    auto_approve: bool = False


class EditScriptRequest(BaseModel):
    script: dict[str, Any]


class ApprovePublishRequest(BaseModel):
    publish_mode: PublishMode = PublishMode.PRIVATE_REVIEW
    scheduled_publish_at: str | None = None
    trigger_now: bool = True
    mock: bool | None = None


def _get_run_dir(run_id: str) -> Path:
    try:
        safe_id = validate_run_id(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    runs_dir = get_runs_dir().resolve()
    run_dir = (runs_dir / safe_id).resolve()
    if run_dir.parent != runs_dir:
        raise HTTPException(status_code=400, detail="Invalid run path.")
    return run_dir


def _launch_background_run(
    *,
    mock: bool,
    run_id: str | None = None,
    from_stage: str | None = None,
    publish_mode: PublishMode | None = None,
    auto_approve: bool = False,
    scheduled_publish_at: str | None = None,
) -> str:
    global _ACTIVE_RUN_ID
    with _ACTIVE_THREAD_LOCK:
        if _ACTIVE_RUN_ID is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Run '{_ACTIVE_RUN_ID}' is already executing. Pause or abort it first.",
            )
        from src.orchestrator.state_machine import generate_run_id

        cfg = load_channel_config()
        chosen_id = validate_run_id(run_id or generate_run_id(get_runs_dir(), cfg.channel.timezone))
        _ACTIVE_RUN_ID = chosen_id

    def _worker() -> None:
        global _ACTIVE_RUN_ID
        try:
            mgr = ManagerOrchestrator(config=load_channel_config(), bible=load_character_bible())
            mgr.run(
                mock=mock,
                run_id=chosen_id,
                from_stage=from_stage,
                publish_mode=publish_mode,
                auto_approve=auto_approve,
                scheduled_publish_at=scheduled_publish_at,
            )
        finally:
            with _ACTIVE_THREAD_LOCK:
                _ACTIVE_RUN_ID = None

    t = threading.Thread(target=_worker, daemon=True, name=f"shortsfactory-{chosen_id}")
    t.start()
    return chosen_id


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_path = STATIC_DIR / "index.html"
    if not html_path.exists():
        return HTMLResponse("<h1>ShortsFactory AI Dashboard UI missing</h1>", status_code=500)
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/api/health")
def health() -> dict[str, Any]:
    cfg = load_channel_config()
    return {
        "status": "ok",
        "service": "shortsfactory-ai",
        "active_run_id": _ACTIVE_RUN_ID,
        "timezone": cfg.channel.timezone,
        "daily_run_time": cfg.channel.daily_run_time,
    }


@app.get("/api/overview")
def overview() -> dict[str, Any]:
    cfg = load_channel_config()
    bible = load_character_bible()
    runs_dir = get_runs_dir()
    budget = BudgetGuard(runs_dir, cfg).get_status()
    quota = QuotaTracker(runs_dir, cfg.youtube).load().model_dump(mode="json")
    topics = TopicHistoryStore(runs_dir).load()
    runs = list_runs(runs_dir)
    return {
        "channel": cfg.channel.model_dump(mode="json"),
        "models": cfg.models.model_dump(mode="json"),
        "active_series": bible.active_series.model_dump(mode="json"),
        "budget": budget,
        "quota": quota,
        "env_status": env_presence_summary(),
        "active_run_id": _ACTIVE_RUN_ID,
        "pipeline_stages": list(PIPELINE_STAGES),
        "topic_archive": list(reversed(topics[-50:])),
        "runs": [
            {
                "run_id": r.run_id,
                "mode": r.mode,
                "publish_mode": r.publish_mode.value,
                "status": r.status.value,
                "current_stage": r.current_stage,
                "total_estimated_cost_usd": r.total_estimated_cost_usd,
                "updated_at": r.updated_at,
                "error_reason": r.error_reason,
            }
            for r in runs[:40]
        ],
    }


@app.get("/api/runs")
def api_list_runs() -> list[dict[str, Any]]:
    return [r.model_dump(mode="json") for r in list_runs(get_runs_dir())]


@app.get("/api/runs/{run_id}")
def api_get_run(run_id: str) -> dict[str, Any]:
    run_dir = _get_run_dir(run_id)
    if not (run_dir / "state.json").exists():
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    state = load_run_state(run_dir)
    summary_text = ""
    summary_path = run_dir / "daily_summary.md"
    if summary_path.exists():
        summary_text = summary_path.read_text(encoding="utf-8")
    return {
        "state": state.model_dump(mode="json"),
        "summary_markdown": summary_text,
        "is_active": _ACTIVE_RUN_ID == run_id,
    }


@app.get("/api/runs/{run_id}/logs")
def api_get_logs(
    run_id: str,
    stage: str | None = Query(default=None),
    limit: int = Query(default=250, ge=1, le=1000),
) -> list[dict[str, Any]]:
    run_dir = _get_run_dir(run_id)
    if not run_dir.exists():
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    return read_logs(run_dir, stage=stage, limit=limit)


@app.get("/api/runs/{run_id}/files/{rel_path:path}")
def api_get_run_file(run_id: str, rel_path: str) -> FileResponse:
    run_dir = _get_run_dir(run_id)
    target = (run_dir / rel_path).resolve()
    if run_dir not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="Artifact file not found.")
    return FileResponse(str(target))


@app.post("/api/runs/start")
def api_start_run(req: StartRunRequest) -> dict[str, Any]:
    auto_approve = req.mock if req.auto_approve is None else req.auto_approve
    publish_mode = req.publish_mode or (
        PublishMode.DRY_RUN if req.mock else load_channel_config().channel.publish_mode
    )
    run_id = _launch_background_run(
        mock=req.mock,
        run_id=req.run_id,
        publish_mode=publish_mode,
        auto_approve=auto_approve,
        scheduled_publish_at=req.scheduled_publish_at,
    )
    return {"accepted": True, "run_id": run_id, "mode": "mock" if req.mock else "live"}


@app.post("/api/runs/{run_id}/pause")
def api_pause_run(run_id: str) -> dict[str, Any]:
    run_dir = _get_run_dir(run_id)
    if not (run_dir / "state.json").exists():
        raise HTTPException(status_code=404, detail="Run not found.")
    state = load_run_state(run_dir)
    state.paused = True
    save_run_state(run_dir, state)
    return {"ok": True, "paused": True, "run_id": run_id}


@app.post("/api/runs/{run_id}/resume")
def api_resume_run(run_id: str) -> dict[str, Any]:
    run_dir = _get_run_dir(run_id)
    if not (run_dir / "state.json").exists():
        raise HTTPException(status_code=404, detail="Run not found.")
    state = load_run_state(run_dir)
    resume_stage = state.current_stage or next(
        (s for s in PIPELINE_STAGES if state.workers[s].status != WorkerStatus.PASSED),
        "video_publisher",
    )
    state.paused = False
    save_run_state(run_dir, state)
    _launch_background_run(
        mock=(state.mode == "mock"),
        run_id=run_id,
        from_stage=resume_stage,
        publish_mode=state.publish_mode,
        auto_approve=state.boss_approved_publish,
        scheduled_publish_at=state.scheduled_publish_at,
    )
    return {"ok": True, "run_id": run_id, "resumed_from": resume_stage}


@app.post("/api/runs/{run_id}/abort")
def api_abort_run(run_id: str) -> dict[str, Any]:
    run_dir = _get_run_dir(run_id)
    if not (run_dir / "state.json").exists():
        raise HTTPException(status_code=404, detail="Run not found.")
    state = load_run_state(run_dir)
    state.abort_requested = True
    save_run_state(run_dir, state)
    return {"ok": True, "abort_requested": True, "run_id": run_id}


@app.post("/api/runs/{run_id}/retry")
def api_retry_stage(run_id: str, req: RetryStageRequest) -> dict[str, Any]:
    if req.from_stage not in PIPELINE_STAGES:
        raise HTTPException(status_code=400, detail=f"Invalid stage '{req.from_stage}'.")
    run_dir = _get_run_dir(run_id)
    if not (run_dir / "state.json").exists():
        raise HTTPException(status_code=404, detail="Run not found.")
    state = load_run_state(run_dir)
    effective_mock = (state.mode == "mock") if req.mock is None else req.mock
    _launch_background_run(
        mock=effective_mock,
        run_id=run_id,
        from_stage=req.from_stage,
        publish_mode=state.publish_mode,
        auto_approve=req.auto_approve or state.boss_approved_publish,
        scheduled_publish_at=state.scheduled_publish_at,
    )
    return {"ok": True, "run_id": run_id, "from_stage": req.from_stage}


@app.put("/api/runs/{run_id}/script")
def api_edit_script(run_id: str, req: EditScriptRequest) -> dict[str, Any]:
    run_dir = _get_run_dir(run_id)
    if not (run_dir / "state.json").exists():
        raise HTTPException(status_code=404, detail="Run not found.")
    try:
        validated = ScriptArtifact.model_validate({**req.script, "run_id": run_id, "stage": "script_writer"})
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid ScriptArtifact: {exc}") from exc

    script_file = run_dir / "script_writer_output.json"
    script_file.write_text(validated.model_dump_json(indent=2) + "\n", encoding="utf-8")

    state = load_run_state(run_dir)
    state.boss_approved_script = True
    state.workers["script_writer"].output_json = validated.model_dump(mode="json")
    state.workers["script_writer"].status = WorkerStatus.PASSED
    save_run_state(run_dir, state)
    return {"ok": True, "run_id": run_id, "script_saved": True}


@app.post("/api/runs/{run_id}/approve-publish")
def api_approve_publish(run_id: str, req: ApprovePublishRequest) -> dict[str, Any]:
    run_dir = _get_run_dir(run_id)
    if not (run_dir / "state.json").exists():
        raise HTTPException(status_code=404, detail="Run not found.")
    state = load_run_state(run_dir)
    state.boss_approved_publish = True
    state.publish_mode = req.publish_mode
    state.scheduled_publish_at = req.scheduled_publish_at
    save_run_state(run_dir, state)

    if req.trigger_now:
        effective_mock = (state.mode == "mock") if req.mock is None else req.mock
        _launch_background_run(
            mock=effective_mock,
            run_id=run_id,
            from_stage="video_publisher",
            publish_mode=req.publish_mode,
            auto_approve=True,
            scheduled_publish_at=req.scheduled_publish_at,
        )
    return {"ok": True, "run_id": run_id, "approved": True, "triggered": req.trigger_now}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ShortsFactory AI Boss Control Center.")
    cfg = load_channel_config()
    parser.add_argument("--host", default=cfg.dashboard.host)
    parser.add_argument("--port", type=int, default=cfg.dashboard.port)
    args = parser.parse_args()

    import uvicorn

    uvicorn.run("src.dashboard.server:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
