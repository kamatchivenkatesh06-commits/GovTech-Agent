"""Pydantic domain, API, and AGY SDK structured-output models."""

from __future__ import annotations

from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class ConnectorType(str, Enum):
    WEB_SEARCH = "web_search"
    HTML_LIST = "html_list"
    SAM_GOV_API = "sam_gov_api"
    MANUAL_REVIEW = "manual_review"


class MatchType(str, Enum):
    INCLUDE = "include"
    EXCLUDE = "exclude"


class QualificationStatus(str, Enum):
    YES = "yes"
    NO = "no"
    PARTIAL = "partial"


class EnforcementLevel(str, Enum):
    MANDATORY = "mandatory"
    PREFERRED = "preferred"
    GOAL = "goal"
    UNKNOWN = "unknown"


class FlagMatchStatus(str, Enum):
    MET = "met"
    GAP = "gap"
    PARTIAL = "partial"
    VERIFY_PDF = "verify_pdf"


class AlertLevel(str, Enum):
    BLOCKER = "blocker"
    WARNING = "warning"
    INFO = "info"
    CLEAR = "clear"


class WorkflowStatus(str, Enum):
    NEW = "New"
    REVIEWING = "Reviewing"
    PURSUING = "Pursuing"
    NO_BID = "No-Bid"


# ---------------------------------------------------------------------------
# Research Sites
# ---------------------------------------------------------------------------


class ResearchSiteBase(BaseModel):
    state_code: str = Field(..., min_length=2, max_length=10, description="US state code or US")
    agency_name: str = Field(..., min_length=1, max_length=120)
    portal_name: str = Field(..., min_length=1, max_length=180)
    base_url: str = Field(..., min_length=4, max_length=500)
    search_domains: str = Field(default="", description="Comma-separated domains for site-scoped search")
    connector_type: ConnectorType = ConnectorType.WEB_SEARCH
    is_active: bool = True
    notes: str = ""


class ResearchSiteCreate(ResearchSiteBase):
    pass


class ResearchSiteUpdate(BaseModel):
    state_code: Optional[str] = None
    agency_name: Optional[str] = None
    portal_name: Optional[str] = None
    base_url: Optional[str] = None
    search_domains: Optional[str] = None
    connector_type: Optional[ConnectorType] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


class ResearchSite(ResearchSiteBase):
    id: int
    last_scanned_at: Optional[str] = None
    created_at: str


# ---------------------------------------------------------------------------
# Keywords
# ---------------------------------------------------------------------------


class KeywordBase(BaseModel):
    term: str = Field(..., min_length=1, max_length=150)
    category: str = Field(default="General", max_length=100)
    match_type: MatchType = MatchType.INCLUDE
    synonyms: str = Field(default="", description="Comma-separated synonyms or related acronyms")
    is_active: bool = True


class KeywordCreate(KeywordBase):
    pass


class KeywordUpdate(BaseModel):
    term: Optional[str] = None
    category: Optional[str] = None
    match_type: Optional[MatchType] = None
    synonyms: Optional[str] = None
    is_active: Optional[bool] = None


class Keyword(KeywordBase):
    id: int
    created_at: str


# ---------------------------------------------------------------------------
# Organizational Qualifications
# ---------------------------------------------------------------------------


class OrgQualificationBase(BaseModel):
    key: str = Field(..., min_length=2, max_length=80)
    label: str = Field(..., min_length=2, max_length=160)
    category: str = Field(default="certification", max_length=80)
    has_qualification: QualificationStatus = QualificationStatus.NO
    details: str = ""


class OrgQualificationCreate(OrgQualificationBase):
    pass


class OrgQualificationUpdate(BaseModel):
    label: Optional[str] = None
    category: Optional[str] = None
    has_qualification: Optional[QualificationStatus] = None
    details: Optional[str] = None


class OrgQualification(OrgQualificationBase):
    id: int
    updated_at: str


# ---------------------------------------------------------------------------
# Opportunity Flags & Opportunities
# ---------------------------------------------------------------------------


class OpportunityFlagBase(BaseModel):
    requirement_type: str = Field(..., description="e.g., Women-Owned Business (WOSB/WBE)")
    org_qual_key: str = Field(default="", description="Matching org_qualifications.key if applicable")
    enforcement: EnforcementLevel = EnforcementLevel.UNKNOWN
    status: FlagMatchStatus = FlagMatchStatus.VERIFY_PDF
    evidence_quote: str = Field(default="", description="Verbatim clause snippet from webpage or PDF")
    evidence_source: str = Field(default="", description="URL or PDF filename and page number")
    confidence: Literal["high", "medium", "low"] = "medium"


class OpportunityFlag(OpportunityFlagBase):
    id: int
    opportunity_id: int


class OpportunityUpsert(BaseModel):
    external_sol_id: str = ""
    state_code: str
    agency_name: str
    title: str
    opp_type: str = "RFP"
    source_url: str
    portal_site_id: Optional[int] = None
    posted_date: str = ""
    due_date: str = ""
    estimated_value: str = ""
    summary: str = ""
    matched_keywords: list[str] = Field(default_factory=list)
    document_urls: list[str] = Field(default_factory=list)
    fit_score: int = Field(default=0, ge=0, le=100)
    score_breakdown: dict[str, int] = Field(default_factory=dict)
    highest_alert_level: AlertLevel = AlertLevel.INFO
    has_mandatory_gap: bool = False
    badge_label: str = "VERIFY IN PDF"
    workflow_status: WorkflowStatus = WorkflowStatus.NEW
    content_hash: str = ""
    flags: list[OpportunityFlagBase] = Field(default_factory=list)


class OpportunityStatusUpdate(BaseModel):
    workflow_status: WorkflowStatus


class Opportunity(OpportunityUpsert):
    id: int
    first_seen_at: str
    last_updated_at: str
    flags: list[OpportunityFlag] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Scan Runs
# ---------------------------------------------------------------------------


class ScanRequest(BaseModel):
    state_codes: list[str] = Field(default_factory=list, description="Optional subset of state codes")
    site_ids: list[int] = Field(default_factory=list, description="Optional subset of research site IDs")
    keyword_terms: list[str] = Field(default_factory=list, description="Optional keyword filter override")
    max_results_per_site: int = Field(default=10, ge=1, le=50)


class ScanRun(BaseModel):
    id: int
    started_at: str
    finished_at: Optional[str] = None
    sites_scanned: int = 0
    new_found: int = 0
    updated_found: int = 0
    manual_check_flags: int = 0
    status: str = "running"
    scope_summary: str = ""
    error_summary: str = ""


# ---------------------------------------------------------------------------
# Structured Output Schemas for Google Antigravity SDK (`response_schema`)
# ---------------------------------------------------------------------------


class ExtractedOpportunityCandidate(BaseModel):
    external_sol_id: str = Field(default="", description="Solicitation/RFP/RFQ number if listed")
    state_code: str = Field(..., description="Two-letter US state code or US")
    agency_name: str = Field(..., description="Issuing department/agency name")
    title: str = Field(..., description="Solicitation title")
    opp_type: Literal["RFP", "RFQ", "RFI", "Sources Sought", "Other"] = "RFP"
    source_url: str = Field(..., description="Official solicitation URL")
    document_urls: list[str] = Field(default_factory=list, description="Linked PDF/DOC solicitation URLs")
    posted_date: str = Field(default="", description="YYYY-MM-DD if available, else raw text")
    due_date: str = Field(default="", description="YYYY-MM-DD if available, else raw text")
    estimated_value: str = Field(default="", description="Estimated budget/value if stated")
    summary: str = Field(..., description="Concise 2-4 sentence technical scope summary")
    matched_keywords: list[str] = Field(default_factory=list)
    portal_blocked_or_login_required: bool = Field(
        default=False,
        description="True if the portal requires login/CAPTCHA or blocks automated fetch",
    )
    block_reason: str = Field(default="", description="Reason manual review is needed if blocked")


class DiscoveredSolicitationBatch(BaseModel):
    candidates: list[ExtractedOpportunityCandidate] = Field(default_factory=list)
    manual_review_notes: list[str] = Field(default_factory=list)


class EvaluatedFlagSchema(BaseModel):
    requirement_type: str = Field(
        ...,
        description="Human-readable requirement name, e.g., Women-Owned Business (WOSB/WBE)",
    )
    org_qual_key: str = Field(
        default="",
        description="Matching key from org profile (e.g. women_owned, ccwis_implementations, hipaa_compliant)",
    )
    enforcement: EnforcementLevel
    status: FlagMatchStatus
    evidence_quote: str = Field(
        default="",
        description="Short verbatim quote from solicitation text or PDF supporting this flag",
    )
    evidence_source: str = Field(
        default="",
        description="URL or PDF filename + page number where the clause appears",
    )
    confidence: Literal["high", "medium", "low"] = "medium"


class QualificationEvaluationResult(BaseModel):
    relevance_score: int = Field(
        ..., ge=0, le=40, description="0-40 score for DOH/Child Welfare/IT/CCWIS relevance"
    )
    summary: str = Field(..., description="Refined technical scope summary")
    opp_type: Literal["RFP", "RFQ", "RFI", "Sources Sought", "Other"] = "RFP"
    external_sol_id: str = ""
    posted_date: str = ""
    due_date: str = ""
    estimated_value: str = ""
    eligibility_summary_missing_on_page: bool = Field(
        default=False,
        description="True if qualifications/set-asides are likely inside an unparsed/gated PDF RFP",
    )
    flags: list[EvaluatedFlagSchema] = Field(default_factory=list)
