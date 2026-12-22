"""Custom Google Antigravity SDK tools for GovTech opportunity research."""

from __future__ import annotations

import json
from typing import Callable

from govtech_agent.config import Settings
from govtech_agent.connectors import fetch_url_content, search_sam_gov
from govtech_agent.schemas import MatchType
from govtech_agent.storage import Repository


def make_research_tools(repo: Repository, settings: Settings) -> list[Callable]:
    """Build custom AGY SDK tool callables bound to the active repository & settings."""

    def get_active_research_context(state_filter: str = "") -> str:
        """Load active research sites, include/exclude keywords, and org qualifications from SQLite.

        Args:
            state_filter: Optional two-letter state code (e.g. 'GA', 'TX') to narrow sites.
        """
        sites = repo.list_sites(active_only=True, state_code=state_filter or None)
        keywords = repo.list_keywords(active_only=True)
        quals = repo.list_qualifications()

        include_kw = [
            {"term": k.term, "category": k.category, "synonyms": k.synonyms}
            for k in keywords
            if k.match_type == MatchType.INCLUDE
        ]
        exclude_kw = [
            {"term": k.term, "synonyms": k.synonyms}
            for k in keywords
            if k.match_type == MatchType.EXCLUDE
        ]
        org_profile = [
            {
                "key": q.key,
                "label": q.label,
                "category": q.category,
                "has_qualification": q.has_qualification.value,
                "details": q.details,
            }
            for q in quals
        ]
        return json.dumps(
            {
                "sites": [
                    {
                        "id": s.id,
                        "state_code": s.state_code,
                        "agency_name": s.agency_name,
                        "portal_name": s.portal_name,
                        "base_url": s.base_url,
                        "search_domains": s.search_domains,
                        "connector_type": s.connector_type.value,
                    }
                    for s in sites
                ],
                "include_keywords": include_kw,
                "exclude_keywords": exclude_kw,
                "org_qualifications": org_profile,
            },
            indent=2,
        )

    async def query_sam_gov_opportunities(
        keywords_csv: str, state_filter: str = "", limit: int = 15
    ) -> str:
        """Query the official SAM.gov Contract Opportunities v2 API.

        Args:
            keywords_csv: Comma-separated search keywords (e.g. 'Child Welfare,Case Management,CCWIS').
            state_filter: Optional two-letter state code filter (e.g. 'GA').
            limit: Maximum number of opportunities to retrieve (1-50).
        """
        kw_list = [k.strip() for k in keywords_csv.split(",") if k.strip()]
        states = [s.strip().upper() for s in state_filter.split(",") if s.strip()]
        res = await search_sam_gov(
            settings.sam_gov_api_key,
            kw_list,
            limit=max(1, min(50, limit)),
            state_filter=states or None,
        )
        return json.dumps(res, indent=2)

    async def fetch_and_parse_solicitation_url(url: str) -> str:
        """Fetch a public HTML page or PDF RFP, detect login/CAPTCHA blocks, and extract clause snippets.

        Args:
            url: Full HTTP(S) URL of a solicitation page or attached PDF document.
        """
        doc = await fetch_url_content(url, snapshots_dir=settings.snapshots_dir)
        return json.dumps(
            {
                "url": doc.url,
                "content_type": doc.content_type,
                "status_code": doc.status_code,
                "blocked": doc.blocked,
                "block_reason": doc.block_reason,
                "page_count": doc.page_count,
                "document_links": doc.document_links,
                "qualification_snippets": doc.qualification_snippets,
                "text_excerpt": doc.text[:14000],
                "content_hash": doc.content_hash,
            },
            indent=2,
        )

    return [
        get_active_research_context,
        query_sam_gov_opportunities,
        fetch_and_parse_solicitation_url,
    ]
