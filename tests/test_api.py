"""FastAPI endpoint integration tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from govtech_agent.api.app import create_app
from govtech_agent.config import PROJECT_ROOT, Settings


def _make_test_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        project_root=PROJECT_ROOT,
        db_path=tmp_path / "api_test.db",
        snapshots_dir=tmp_path / "snapshots",
        agy_storage_dir=tmp_path / "agy",
        data_dir=PROJECT_ROOT / "data",
        gemini_api_key="",
        sam_gov_api_key="",
        host="127.0.0.1",
        port=8000,
        gemini_model=None,
    )
    app = create_app(settings)
    return TestClient(app)


def test_api_crud_and_scan_guard(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)

    health = client.get("/api/health")
    assert health.status_code == 200
    data = health.json()
    assert data["gemini_configured"] is False
    assert data["stats"]["active_sites"] >= 10

    # Dashboard HTML served
    home = client.get("/")
    assert home.status_code == 200
    assert "GovTech-Agent" in home.text

    # Add keyword
    kw_resp = client.post(
        "/api/keywords",
        json={
            "term": "Foster Care Case Management",
            "category": "Child Welfare",
            "match_type": "include",
            "synonyms": "foster care IT",
        },
    )
    assert kw_resp.status_code == 201

    # Import state template
    imp_resp = client.post("/api/sites/import-csv", json={"use_template": True})
    assert imp_resp.status_code == 200
    assert imp_resp.json()["added"] >= 15

    # Trigger scan without GEMINI_API_KEY should fail cleanly with 400
    scan_resp = client.post("/api/scans/run", json={"state_codes": ["GA"]})
    assert scan_resp.status_code == 400
    assert "GEMINI_API_KEY" in scan_resp.json()["detail"]
