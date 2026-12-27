"""FastAPI Boss Control Center dashboard route tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.dashboard.server import app
from src.orchestrator.manager import ManagerOrchestrator
from src.schemas.artifacts import PublishMode
from src.utils.config import load_channel_config, load_character_bible


def test_dashboard_routes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SHORTSFACTORY_RUNS_DIR", str(tmp_path))
    cfg = load_channel_config()
    bible = load_character_bible()
    mgr = ManagerOrchestrator(config=cfg, bible=bible, runs_dir=tmp_path)
    mgr.run(mock=True, run_id="dash_001", publish_mode=PublishMode.DRY_RUN, auto_approve=True)

    client = TestClient(app)

    # HTML index
    r = client.get("/")
    assert r.status_code == 200
    assert "ShortsFactory AI" in r.text

    # Health & overview
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    ov = client.get("/api/overview")
    assert ov.status_code == 200
    ov_json = ov.json()
    assert ov_json["budget"]["daily_budget_usd"] == cfg.channel.daily_budget_usd
    assert ov_json["quota"]["videos_insert_limit"] == 100
    assert any(item["run_id"] == "dash_001" for item in ov_json["runs"])

    # Run details & logs & artifact file
    rd = client.get("/api/runs/dash_001")
    assert rd.status_code == 200
    assert rd.json()["state"]["status"] == "passed"

    lg = client.get("/api/runs/dash_001/logs?stage=script_writer")
    assert lg.status_code == 200
    assert len(lg.json()) >= 1

    mf = client.get("/api/runs/dash_001/files/thumbnail.png")
    assert mf.status_code == 200

    # Path traversal rejected
    bad = client.get("/api/runs/dash_001/files/../../config/channel.yaml")
    assert bad.status_code in (400, 404)

    # Pause & abort flags persist cleanly
    p = client.post("/api/runs/dash_001/pause")
    assert p.status_code == 200
    assert p.json()["paused"] is True

    a = client.post("/api/runs/dash_001/abort")
    assert a.status_code == 200
    assert a.json()["abort_requested"] is True
