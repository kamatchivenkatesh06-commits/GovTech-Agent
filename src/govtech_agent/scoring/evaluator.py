"""Deterministic Fit Score calculation, profile reconciliation, and badge classification."""

from __future__ import annotations

from dataclasses import dataclass

from govtech_agent.schemas import (
    AlertLevel,
    EnforcementLevel,
    FlagMatchStatus,
    Opportunity,
    OpportunityFlagBase,
    OpportunityUpsert,
    OrgQualification,
    QualificationEvaluationResult,
    QualificationStatus,
)

ALIAS_TO_QUAL_KEY: tuple[tuple[tuple[str, ...], str], ...] = (
    (("women-owned", "women owned", "wosb", "wbe", "woman owned"), "women_owned"),
    (("mbe", "minority-owned", "minority owned"), "mbe"),
    (("dbe", "disadvantaged business"), "dbe"),
    (("sbe", "small business"), "sbe"),
    (("8(a)", "sba 8a"), "sba_8a"),
    (("hubzone",), "hubzone"),
    (("sdvosb", "service-disabled veteran", "veteran-owned"), "sdvosb"),
    (("ccwis", "sacwis", "title iv-e"), "ccwis_implementations"),
    (("child welfare", "case management"), "child_welfare_case_mgmt"),
    (("hipaa", "hitech", "phi"), "hipaa_compliant"),
    (("soc 2", "soc2"), "soc2_type2"),
    (("fedramp", "stateramp"), "fedramp"),
    (("onshore", "u.s. based", "us-based", "domestic"), "us_based_team"),
    (("team georgia", "georgia vendor"), "ga_vendor_reg"),
    (("cmbl", "texas dir"), "tx_vendor_reg"),
    (("mfmp", "myfloridamarketplace"), "fl_vendor_reg"),
    (("ohiobuys",), "oh_vendor_reg"),
)


@dataclass
class ScoredOutcome:
    fit_score: int
    score_breakdown: dict[str, int]
    highest_alert_level: AlertLevel
    has_mandatory_gap: bool
    badge_label: str
    reconciled_flags: list[OpportunityFlagBase]


def infer_org_qual_key(requirement_type: str, explicit_key: str = "") -> str:
    if explicit_key and explicit_key.strip():
        return explicit_key.strip().lower()
    lower = requirement_type.lower()
    for aliases, qual_key in ALIAS_TO_QUAL_KEY:
        if any(alias in lower for alias in aliases):
            return qual_key
    return ""


def reconcile_flags_with_profile(
    flags: list[OpportunityFlagBase],
    org_qualifications: list[OrgQualification],
) -> list[OpportunityFlagBase]:
    """Ensure every flag's status accurately reflects the current OrgQualification table."""
    qual_by_key = {q.key: q for q in org_qualifications}
    reconciled: list[OpportunityFlagBase] = []

    for flag in flags:
        qual_key = infer_org_qual_key(flag.requirement_type, flag.org_qual_key)
        status = flag.status

        if qual_key and qual_key in qual_by_key:
            q = qual_by_key[qual_key]
            if q.has_qualification == QualificationStatus.YES:
                status = FlagMatchStatus.MET
            elif q.has_qualification == QualificationStatus.PARTIAL:
                status = FlagMatchStatus.PARTIAL
            elif q.has_qualification == QualificationStatus.NO:
                status = FlagMatchStatus.GAP

        reconciled.append(
            OpportunityFlagBase(
                requirement_type=flag.requirement_type,
                org_qual_key=qual_key,
                enforcement=flag.enforcement,
                status=status,
                evidence_quote=flag.evidence_quote,
                evidence_source=flag.evidence_source,
                confidence=flag.confidence,
            )
        )
    return reconciled


def score_opportunity(
    *,
    relevance_score: int,
    flags: list[OpportunityFlagBase],
    org_qualifications: list[OrgQualification],
    eligibility_summary_missing_on_page: bool = False,
    portal_blocked: bool = False,
) -> ScoredOutcome:
    """Compute Fit Score (0-100) and alert badge from flags and org profile."""
    reconciled = reconcile_flags_with_profile(flags, org_qualifications)

    relevance = max(0, min(40, int(relevance_score)))

    mandatory_gaps = [
        f
        for f in reconciled
        if f.enforcement == EnforcementLevel.MANDATORY and f.status == FlagMatchStatus.GAP
    ]
    mandatory_partials = [
        f
        for f in reconciled
        if f.enforcement == EnforcementLevel.MANDATORY and f.status == FlagMatchStatus.PARTIAL
    ]
    verify_flags = [f for f in reconciled if f.status == FlagMatchStatus.VERIFY_PDF]
    preference_gaps = [
        f
        for f in reconciled
        if f.enforcement in (EnforcementLevel.PREFERRED, EnforcementLevel.GOAL)
        and f.status != FlagMatchStatus.MET
    ]

    # Mandatory qualification match (0-35)
    if mandatory_gaps:
        mandatory_pts = 0
    elif mandatory_partials:
        mandatory_pts = 18
    elif verify_flags or eligibility_summary_missing_on_page:
        mandatory_pts = 22
    else:
        mandatory_pts = 35

    # Compliance & readiness (0-15)
    qual_map = {q.key: q for q in org_qualifications}
    compliance_keys = ("hipaa_compliant", "soc2_type2", "us_based_team")
    compliance_pts = 0
    for key in compliance_keys:
        q = qual_map.get(key)
        if q:
            if q.has_qualification == QualificationStatus.YES:
                compliance_pts += 5
            elif q.has_qualification == QualificationStatus.PARTIAL:
                compliance_pts += 3
    compliance_pts = min(15, compliance_pts)

    # Experience & preferences bonus (0-10)
    pref_pts = 0
    ccwis_q = qual_map.get("ccwis_implementations")
    cw_q = qual_map.get("child_welfare_case_mgmt")
    if ccwis_q and ccwis_q.has_qualification == QualificationStatus.YES:
        pref_pts += 5
    if cw_q and cw_q.has_qualification == QualificationStatus.YES:
        pref_pts += 3
    if not preference_gaps:
        pref_pts += 2
    pref_pts = min(10, pref_pts)

    raw_total = relevance + mandatory_pts + compliance_pts + pref_pts
    # Keep mandatory gaps clearly ranked lower while preserving visibility
    fit_score = min(raw_total, 45) if mandatory_gaps else min(100, raw_total)

    has_mandatory_gap = len(mandatory_gaps) > 0

    if portal_blocked:
        alert_level = AlertLevel.WARNING
        badge = "MANUAL PORTAL"
    elif has_mandatory_gap:
        alert_level = AlertLevel.BLOCKER
        badge = "MANDATORY GAP"
    elif eligibility_summary_missing_on_page or verify_flags:
        alert_level = AlertLevel.WARNING
        badge = "VERIFY IN PDF"
    elif preference_gaps:
        alert_level = AlertLevel.INFO
        badge = "GOAL / PREFERENCE"
    else:
        alert_level = AlertLevel.CLEAR
        badge = "QUALIFIED MATCH"

    return ScoredOutcome(
        fit_score=fit_score,
        score_breakdown={
            "relevance": relevance,
            "mandatory_match": mandatory_pts,
            "compliance": compliance_pts,
            "experience_and_bonus": pref_pts,
        },
        highest_alert_level=alert_level,
        has_mandatory_gap=has_mandatory_gap,
        badge_label=badge,
        reconciled_flags=reconciled,
    )


def build_opportunity_upsert_from_evaluation(
    *,
    state_code: str,
    agency_name: str,
    title: str,
    source_url: str,
    portal_site_id: int | None,
    matched_keywords: list[str],
    document_urls: list[str],
    content_hash: str,
    evaluation: QualificationEvaluationResult,
    org_qualifications: list[OrgQualification],
    portal_blocked: bool = False,
) -> OpportunityUpsert:
    """Convert an LLM QualificationEvaluationResult into a scored OpportunityUpsert."""
    base_flags = [
        OpportunityFlagBase(
            requirement_type=f.requirement_type,
            org_qual_key=f.org_qual_key,
            enforcement=f.enforcement,
            status=f.status,
            evidence_quote=f.evidence_quote,
            evidence_source=f.evidence_source,
            confidence=f.confidence,
        )
        for f in evaluation.flags
    ]

    scored = score_opportunity(
        relevance_score=evaluation.relevance_score,
        flags=base_flags,
        org_qualifications=org_qualifications,
        eligibility_summary_missing_on_page=evaluation.eligibility_summary_missing_on_page,
        portal_blocked=portal_blocked,
    )

    return OpportunityUpsert(
        external_sol_id=evaluation.external_sol_id,
        state_code=state_code,
        agency_name=agency_name,
        title=title,
        opp_type=evaluation.opp_type,
        source_url=source_url,
        portal_site_id=portal_site_id,
        posted_date=evaluation.posted_date,
        due_date=evaluation.due_date,
        estimated_value=evaluation.estimated_value,
        summary=evaluation.summary,
        matched_keywords=matched_keywords,
        document_urls=document_urls,
        fit_score=scored.fit_score,
        score_breakdown=scored.score_breakdown,
        highest_alert_level=scored.highest_alert_level,
        has_mandatory_gap=scored.has_mandatory_gap,
        badge_label=scored.badge_label,
        content_hash=content_hash,
        flags=scored.reconciled_flags,
    )


def rescore_existing_opportunity(
    opp: Opportunity,
    org_qualifications: list[OrgQualification],
) -> OpportunityUpsert:
    """Re-score an already-stored opportunity when org qualifications change."""
    rel = opp.score_breakdown.get("relevance", 30)
    base_flags = [
        OpportunityFlagBase(
            requirement_type=f.requirement_type,
            org_qual_key=f.org_qual_key,
            enforcement=f.enforcement,
            status=f.status,
            evidence_quote=f.evidence_quote,
            evidence_source=f.evidence_source,
            confidence=f.confidence,
        )
        for f in opp.flags
    ]
    missing_flag = opp.badge_label == "VERIFY IN PDF" and not any(
        f.status == FlagMatchStatus.VERIFY_PDF for f in base_flags
    )
    portal_blocked = opp.badge_label == "MANUAL PORTAL"

    scored = score_opportunity(
        relevance_score=rel,
        flags=base_flags,
        org_qualifications=org_qualifications,
        eligibility_summary_missing_on_page=missing_flag,
        portal_blocked=portal_blocked,
    )

    return OpportunityUpsert(
        external_sol_id=opp.external_sol_id,
        state_code=opp.state_code,
        agency_name=opp.agency_name,
        title=opp.title,
        opp_type=opp.opp_type,
        source_url=opp.source_url,
        portal_site_id=opp.portal_site_id,
        posted_date=opp.posted_date,
        due_date=opp.due_date,
        estimated_value=opp.estimated_value,
        summary=opp.summary,
        matched_keywords=opp.matched_keywords,
        document_urls=opp.document_urls,
        fit_score=scored.fit_score,
        score_breakdown=scored.score_breakdown,
        highest_alert_level=scored.highest_alert_level,
        has_mandatory_gap=scored.has_mandatory_gap,
        badge_label=scored.badge_label,
        workflow_status=opp.workflow_status,
        content_hash=opp.content_hash,
        flags=scored.reconciled_flags,
    )
