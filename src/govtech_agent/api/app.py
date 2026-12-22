"""FastAPI backend for GovTech-Agent."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from govtech_agent.agents import ask_research_assistant, run_research_scan
from govtech_agent.config import Settings, get_settings
from govtech_agent.schemas import (
    Keyword,
    KeywordCreate,
    KeywordUpdate,
    Opportunity,
    OpportunityStatusUpdate,
    OrgQualification,
    OrgQualificationCreate,
    OrgQualificationUpdate,
    ResearchSite,
    ResearchSiteCreate,
    ResearchSiteUpdate,
    ScanRequest,
    ScanRun,
)
from govtech_agent.scoring import rescore_existing_opportunity
from govtech_agent.storage import Repository, init_db

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class CsvImportBody(BaseModel):
    csv_text: str = ""
    use_template: bool = False


class AssistantChatBody(BaseModel):
    message: str = Field(..., min_length=2, max_length=4000)


def _recompute_all_opportunities(repo: Repository) -> int:
    quals = repo.list_qualifications()
    opps = repo.list_opportunities()
    for opp in opps:
        updated = rescore_existing_opportunity(opp, quals)
        repo.upsert_opportunity(updated)
    return len(opps)


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    settings = custom_settings or get_settings()
    init_db(settings.db_path, settings.data_dir)
    repo = Repository(settings.db_path)

    app = FastAPI(
        title="GovTech-Agent",
        description="US Department of Health & Child Welfare IT Opportunity Research Agent",
        version="0.1.0",
    )

    # Store references on app.state for tests/introspection
    app.state.settings = settings
    app.state.repo = repo

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_dashboard() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    # ------------------------------------------------------------------
    # Health & Stats
    # ------------------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict:
        key_ok = bool(
            settings.gemini_api_key
            and settings.gemini_api_key != "your_gemini_api_key_here"
        )
        return {
            "status": "ok",
            "gemini_configured": key_ok,
            "sam_gov_configured": bool(settings.sam_gov_api_key),
            "db_path": str(settings.db_path),
            "stats": repo.get_dashboard_stats(),
        }

    @app.get("/api/stats")
    def stats() -> dict:
        return repo.get_dashboard_stats()

    # ------------------------------------------------------------------
    # Opportunities
    # ------------------------------------------------------------------

    @app.get("/api/opportunities", response_model=list[Opportunity])
    def list_opportunities(
        state_code: Optional[str] = Query(default=None),
        opp_type: Optional[str] = Query(default=None),
        alert_level: Optional[str] = Query(default=None),
        workflow_status: Optional[str] = Query(default=None),
        keyword: Optional[str] = Query(default=None),
        min_score: Optional[int] = Query(default=None, ge=0, le=100),
        search: Optional[str] = Query(default=None),
    ) -> list[Opportunity]:
        return repo.list_opportunities(
            state_code=state_code,
            opp_type=opp_type,
            alert_level=alert_level,
            workflow_status=workflow_status,
            keyword=keyword,
            min_score=min_score,
            search=search,
        )

    @app.get("/api/opportunities/export.csv")
    def export_opportunities_csv(
        state_code: Optional[str] = Query(default=None),
        opp_type: Optional[str] = Query(default=None),
        alert_level: Optional[str] = Query(default=None),
        workflow_status: Optional[str] = Query(default=None),
        keyword: Optional[str] = Query(default=None),
        min_score: Optional[int] = Query(default=None, ge=0, le=100),
        search: Optional[str] = Query(default=None),
    ) -> PlainTextResponse:
        opps = repo.list_opportunities(
            state_code=state_code,
            opp_type=opp_type,
            alert_level=alert_level,
            workflow_status=workflow_status,
            keyword=keyword,
            min_score=min_score,
            search=search,
        )
        csv_body = repo.export_opportunities_csv(opps)
        return PlainTextResponse(
            content=csv_body,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="govtech_opportunities.csv"'},
        )

    @app.patch("/api/opportunities/{opp_id}/status", response_model=Opportunity)
    def update_opportunity_status(opp_id: int, body: OpportunityStatusUpdate) -> Opportunity:
        updated = repo.update_opportunity_status(opp_id, body.workflow_status)
        if not updated:
            raise HTTPException(status_code=404, detail="Opportunity not found")
        return updated

    @app.delete("/api/opportunities/{opp_id}")
    def delete_opportunity(opp_id: int) -> dict:
        if not repo.delete_opportunity(opp_id):
            raise HTTPException(status_code=404, detail="Opportunity not found")
        return {"deleted": True}

    # ------------------------------------------------------------------
    # Research Sites
    # ------------------------------------------------------------------

    @app.get("/api/sites", response_model=list[ResearchSite])
    def list_sites(
        active_only: bool = False,
        state_code: Optional[str] = None,
    ) -> list[ResearchSite]:
        return repo.list_sites(active_only=active_only, state_code=state_code)

    @app.post("/api/sites", response_model=ResearchSite, status_code=201)
    def create_site(body: ResearchSiteCreate) -> ResearchSite:
        try:
            return repo.create_site(body)
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Site base_url already exists") from exc

    @app.patch("/api/sites/{site_id}", response_model=ResearchSite)
    def update_site(site_id: int, body: ResearchSiteUpdate) -> ResearchSite:
        updated = repo.update_site(site_id, body)
        if not updated:
            raise HTTPException(status_code=404, detail="Site not found")
        return updated

    @app.delete("/api/sites/{site_id}")
    def delete_site(site_id: int) -> dict:
        if not repo.delete_site(site_id):
            raise HTTPException(status_code=404, detail="Site not found")
        return {"deleted": True}

    @app.post("/api/sites/import-csv")
    def import_sites_csv(body: CsvImportBody) -> dict:
        csv_text = body.csv_text
        if body.use_template:
            tpl = settings.data_dir / "states_50_template.csv"
            if not tpl.exists():
                raise HTTPException(status_code=404, detail="State expansion template not found")
            csv_text = tpl.read_text(encoding="utf-8")
        if not csv_text.strip():
            raise HTTPException(status_code=400, detail="CSV content is empty")
        return repo.import_sites_csv(csv_text)

    # ------------------------------------------------------------------
    # Keywords
    # ------------------------------------------------------------------

    @app.get("/api/keywords", response_model=list[Keyword])
    def list_keywords(active_only: bool = False) -> list[Keyword]:
        return repo.list_keywords(active_only=active_only)

    @app.post("/api/keywords", response_model=Keyword, status_code=201)
    def create_keyword(body: KeywordCreate) -> Keyword:
        try:
            return repo.create_keyword(body)
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Keyword term already exists") from exc

    @app.patch("/api/keywords/{keyword_id}", response_model=Keyword)
    def update_keyword(keyword_id: int, body: KeywordUpdate) -> Keyword:
        updated = repo.update_keyword(keyword_id, body)
        if not updated:
            raise HTTPException(status_code=404, detail="Keyword not found")
        return updated

    @app.delete("/api/keywords/{keyword_id}")
    def delete_keyword(keyword_id: int) -> dict:
        if not repo.delete_keyword(keyword_id):
            raise HTTPException(status_code=404, detail="Keyword not found")
        return {"deleted": True}

    # ------------------------------------------------------------------
    # Organizational Qualifications
    # ------------------------------------------------------------------

    @app.get("/api/qualifications", response_model=list[OrgQualification])
    def list_qualifications() -> list[OrgQualification]:
        return repo.list_qualifications()

    @app.post("/api/qualifications", response_model=OrgQualification, status_code=201)
    def create_qualification(body: OrgQualificationCreate) -> OrgQualification:
        try:
            created = repo.create_qualification(body)
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Qualification key already exists") from exc
        _recompute_all_opportunities(repo)
        return created

    @app.patch("/api/qualifications/{qual_id}", response_model=OrgQualification)
    def update_qualification(qual_id: int, body: OrgQualificationUpdate) -> OrgQualification:
        updated = repo.update_qualification(qual_id, body)
        if not updated:
            raise HTTPException(status_code=404, detail="Qualification not found")
        _recompute_all_opportunities(repo)
        return updated

    @app.delete("/api/qualifications/{qual_id}")
    def delete_qualification(qual_id: int) -> dict:
        if not repo.delete_qualification(qual_id):
            raise HTTPException(status_code=404, detail="Qualification not found")
        _recompute_all_opportunities(repo)
        return {"deleted": True}

    # ------------------------------------------------------------------
    # Scans & Assistant
    # ------------------------------------------------------------------

    @app.get("/api/scans", response_model=list[ScanRun])
    def list_scans(limit: int = Query(default=20, ge=1, le=100)) -> list[ScanRun]:
        return repo.list_scan_runs(limit=limit)

    @app.get("/api/scans/{scan_id}", response_model=ScanRun)
    def get_scan(scan_id: int) -> ScanRun:
        scan = repo.get_scan_run(scan_id)
        if not scan:
            raise HTTPException(status_code=404, detail="Scan run not found")
        return scan

    @app.post("/api/scans/run", response_model=ScanRun, status_code=202)
    def trigger_scan(body: ScanRequest, background_tasks: BackgroundTasks) -> ScanRun:
        if not settings.gemini_api_key or settings.gemini_api_key == "your_gemini_api_key_here":
            raise HTTPException(
                status_code=400,
                detail=(
                    "GEMINI_API_KEY is not configured in .env. "
                    "Add your key from https://aistudio.google.com/app/api-keys and restart."
                ),
            )

        all_active = repo.list_sites(active_only=True)
        sites = all_active
        if body.site_ids:
            id_set = set(body.site_ids)
            sites = [s for s in sites if s.id in id_set]
        if body.state_codes:
            st_set = {s.upper().strip() for s in body.state_codes if s.strip()}
            sites = [s for s in sites if s.state_code.upper() in st_set]

        if not sites:
            raise HTTPException(status_code=400, detail="No active research sites match your selection.")

        scope_desc = (
            f"{len(sites)} site(s) across states: "
            + ", ".join(sorted({s.state_code for s in sites}))
        )
        scan = repo.create_scan_run(scope_desc)

        def _run_sync() -> None:
            asyncio.run(run_research_scan(repo, settings, body, scan_id=scan.id))

        background_tasks.add_task(_run_sync)
        return scan

    @app.post("/api/assistant/chat")
    async def assistant_chat(body: AssistantChatBody) -> dict[str, str]:
        if not settings.gemini_api_key or settings.gemini_api_key == "your_gemini_api_key_here":
            raise HTTPException(
                status_code=400,
                detail="GEMINI_API_KEY is not configured in .env.",
            )
        reply = await ask_research_assistant(body.message, repo, settings)
        return {"reply": reply}

    return app


app = create_app()
