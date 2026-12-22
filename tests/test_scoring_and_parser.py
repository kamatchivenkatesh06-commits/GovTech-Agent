"""Tests for Fit Score calculation, WOSB/CCWIS flagging, and HTML/snippet parsing."""

from __future__ import annotations

from pathlib import Path

from govtech_agent.config import PROJECT_ROOT
from govtech_agent.connectors import extract_qualification_snippets, parse_html_bytes
from govtech_agent.schemas import (
    AlertLevel,
    EnforcementLevel,
    FlagMatchStatus,
    OpportunityFlagBase,
    QualificationStatus,
)
from govtech_agent.scoring import rescore_existing_opportunity, score_opportunity
from govtech_agent.storage import Repository, init_db


def test_wosb_mandatory_gap_and_rescore(tmp_path: Path) -> None:
    db_path = tmp_path / "score.db"
    init_db(db_path, PROJECT_ROOT / "data")
    repo = Repository(db_path)

    quals = repo.list_qualifications()

    # Scenario 1: RFP mandates Women-Owned Business (currently 'no' in profile)
    wosb_flag = OpportunityFlagBase(
        requirement_type="Women-Owned Business Enterprise (WOSB/WBE)",
        org_qual_key="",  # Test alias inference too!
        enforcement=EnforcementLevel.MANDATORY,
        status=FlagMatchStatus.GAP,
        evidence_quote="Offeror must be a certified Women-Owned Business Enterprise (WBE).",
        evidence_source="GA_RFP.pdf [Page 8]",
    )
    ccwis_flag = OpportunityFlagBase(
        requirement_type="CCWIS Implementations",
        org_qual_key="",
        enforcement=EnforcementLevel.MANDATORY,
        status=FlagMatchStatus.VERIFY_PDF,
        evidence_quote="Minimum 2 prior CCWIS implementations required.",
        evidence_source="GA_RFP.pdf [Page 9]",
    )

    outcome = score_opportunity(
        relevance_score=38,
        flags=[wosb_flag, ccwis_flag],
        org_qualifications=quals,
    )
    assert outcome.has_mandatory_gap is True
    assert outcome.highest_alert_level == AlertLevel.BLOCKER
    assert outcome.badge_label == "MANDATORY GAP"
    assert outcome.fit_score <= 45
    assert outcome.reconciled_flags[0].org_qual_key == "women_owned"
    assert outcome.reconciled_flags[0].status == FlagMatchStatus.GAP
    # CCWIS should resolve to MET from the seeded 2 CCWIS implementations!
    assert outcome.reconciled_flags[1].org_qual_key == "ccwis_implementations"
    assert outcome.reconciled_flags[1].status == FlagMatchStatus.MET

    # Store opportunity and then toggle women_owned -> YES
    from govtech_agent.schemas import OpportunityUpsert

    opp, _ = repo.upsert_opportunity(
        OpportunityUpsert(
            external_sol_id="GA-999",
            state_code="GA",
            agency_name="Georgia DPH",
            title="Case Management System RFP",
            opp_type="RFP",
            source_url="https://dph.georgia.gov/rfp-999",
            fit_score=outcome.fit_score,
            score_breakdown=outcome.score_breakdown,
            highest_alert_level=outcome.highest_alert_level,
            has_mandatory_gap=outcome.has_mandatory_gap,
            badge_label=outcome.badge_label,
            flags=outcome.reconciled_flags,
        )
    )

    wosb_qual = next(q for q in quals if q.key == "women_owned")
    from govtech_agent.schemas import OrgQualificationUpdate

    repo.update_qualification(
        wosb_qual.id, OrgQualificationUpdate(has_qualification=QualificationStatus.YES)
    )
    new_quals = repo.list_qualifications()
    rescored = rescore_existing_opportunity(opp, new_quals)
    assert rescored.has_mandatory_gap is False
    assert rescored.badge_label == "QUALIFIED MATCH"
    assert rescored.highest_alert_level == AlertLevel.CLEAR
    assert rescored.fit_score > outcome.fit_score


def test_html_parser_and_snippet_extraction() -> None:
    html = """
    <html>
      <body>
        <h1>Georgia DHS Child Welfare Case Management RFP</h1>
        <p>Mandatory Qualification: Proposer must be a certified Women-Owned Business (WOSB).</p>
        <p>Minimum 2 CCWIS implementations and HIPAA compliance required.</p>
        <a href="/docs/rfp_package.pdf">Download Full RFP PDF</a>
        <script>console.log('ignored');</script>
      </body>
    </html>
    """
    text, links = parse_html_bytes(html, "https://dhs.georgia.gov/procurements")
    assert "Georgia DHS Child Welfare Case Management RFP" in text
    assert "ignored" not in text
    assert links == ["https://dhs.georgia.gov/docs/rfp_package.pdf"]

    snippets = extract_qualification_snippets(text)
    assert any("Women-Owned" in s for s in snippets)
    assert any("CCWIS" in s for s in snippets)
