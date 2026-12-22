"""Tests for SQLite initialization, seeding, deduplication, and CSV import/export."""

from __future__ import annotations

from pathlib import Path

from govtech_agent.config import PROJECT_ROOT
from govtech_agent.schemas import (
    AlertLevel,
    ConnectorType,
    EnforcementLevel,
    FlagMatchStatus,
    KeywordCreate,
    MatchType,
    OpportunityFlagBase,
    OpportunityUpsert,
    ResearchSiteCreate,
    WorkflowStatus,
)
from govtech_agent.storage import Repository, init_db


def test_seed_and_crud(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    data_dir = PROJECT_ROOT / "data"
    init_db(db_path, data_dir)

    repo = Repository(db_path)

    sites = repo.list_sites()
    states = {s.state_code for s in sites}
    assert {"GA", "TX", "FL", "OH", "US"}.issubset(states)

    quals = {q.key: q for q in repo.list_qualifications()}
    assert "ccwis_implementations" in quals
    assert quals["ccwis_implementations"].has_qualification.value == "yes"
    assert "2" in quals["ccwis_implementations"].details

    # Incremental site & keyword additions
    new_site = repo.create_site(
        ResearchSiteCreate(
            state_code="NC",
            agency_name="NCDHHS",
            portal_name="NC eVP",
            base_url="https://evp.nc.gov/solicitations",
            search_domains="evp.nc.gov",
            connector_type=ConnectorType.WEB_SEARCH,
        )
    )
    assert new_site.state_code == "NC"

    new_kw = repo.create_keyword(
        KeywordCreate(
            term="Title IV-E Eligibility",
            category="Child Welfare",
            match_type=MatchType.INCLUDE,
            synonyms="IV-E,foster care eligibility",
        )
    )
    assert new_kw.term == "Title IV-E Eligibility"

    # CSV expansion template import
    tpl_text = (data_dir / "states_50_template.csv").read_text(encoding="utf-8")
    res = repo.import_sites_csv(tpl_text)
    assert res["added"] >= 15


def test_opportunity_dedupe_and_csv_export(tmp_path: Path) -> None:
    db_path = tmp_path / "dedupe.db"
    init_db(db_path, PROJECT_ROOT / "data")
    repo = Repository(db_path)

    payload1 = OpportunityUpsert(
        external_sol_id="GA-DHS-2026-001",
        state_code="GA",
        agency_name="Georgia DHS / DFCS",
        title="Child Welfare CCWIS Modernization RFP",
        opp_type="RFP",
        source_url="https://ssl.doas.state.ga.us/gpr/opp/123/",
        due_date="2027-01-30",
        summary="Modernize child welfare case management system.",
        matched_keywords=["Child Welfare", "CCWIS", "Case Management"],
        fit_score=88,
        highest_alert_level=AlertLevel.CLEAR,
        has_mandatory_gap=False,
        badge_label="QUALIFIED MATCH",
        flags=[
            OpportunityFlagBase(
                requirement_type="CCWIS Implementations Completed (2+)",
                org_qual_key="ccwis_implementations",
                enforcement=EnforcementLevel.MANDATORY,
                status=FlagMatchStatus.MET,
                evidence_quote="Vendor must demonstrate at least 2 CCWIS implementations.",
                evidence_source="RFP.pdf [Page 12]",
            )
        ],
    )
    opp1, is_new1 = repo.upsert_opportunity(payload1)
    assert is_new1 is True
    assert opp1.id > 0

    # Upserting same solicitation ID (different trailing URL) updates rather than duplicates
    payload2 = payload1.model_copy(
        update={
            "source_url": "https://ssl.doas.state.ga.us/gpr/opp/123",
            "title": "Child Welfare CCWIS Modernization RFP (Addendum 1)",
        }
    )
    opp2, is_new2 = repo.upsert_opportunity(payload2)
    assert is_new2 is False
    assert opp2.id == opp1.id
    assert "Addendum 1" in opp2.title
    assert len(repo.list_opportunities()) == 1

    repo.update_opportunity_status(opp2.id, WorkflowStatus.PURSUING)
    csv_out = repo.export_opportunities_csv(repo.list_opportunities())
    assert "GA-DHS-2026-001" in csv_out
    assert "Pursuing" in csv_out
