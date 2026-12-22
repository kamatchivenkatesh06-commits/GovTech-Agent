"""Official SAM.gov Opportunities v2 API connector."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from govtech_agent.schemas import ExtractedOpportunityCandidate

SAM_API_URL = "https://api.sam.gov/opportunities/v2/search"


def _map_opp_type(raw_type: str) -> str:
    val = (raw_type or "").lower()
    if "sources sought" in val or "rfi" in val:
        return "RFI" if "rfi" in val else "Sources Sought"
    if "rfq" in val or "quote" in val:
        return "RFQ"
    if "solicitation" in val or "rfp" in val or "combined" in val:
        return "RFP"
    return "Other"


async def search_sam_gov(
    api_key: str,
    keywords: list[str],
    *,
    days_back: int = 45,
    limit: int = 15,
    state_filter: list[str] | None = None,
) -> dict[str, Any]:
    """Query SAM.gov public v2 opportunities endpoint for IT/Health RFPs/RFQs/RFIs."""
    if not api_key:
        return {
            "status": "skipped",
            "reason": "SAM_GOV_API_KEY is not configured. Use web_search fallback on sam.gov.",
            "candidates": [],
        }

    now = datetime.now(timezone.utc)
    posted_from = (now - timedelta(days=days_back)).strftime("%m/%d/%Y")
    posted_to = now.strftime("%m/%d/%Y")

    # Combine top keywords into a concise query string
    query_terms = [k.strip() for k in keywords if k.strip()][:5]
    title_query = " OR ".join(f'"{t}"' if " " in t else t for t in query_terms) or "Case Management"

    params: dict[str, Any] = {
        "api_key": api_key,
        "postedFrom": posted_from,
        "postedTo": posted_to,
        "limit": min(limit, 50),
        "title": title_query,
        "ptype": "p,r,o,k",  # Presolicitation, Sources Sought, Solicitation, Combined
    }
    if state_filter:
        states = [s.upper() for s in state_filter if s.upper() != "US"]
        if len(states) == 1:
            params["state"] = states[0]

    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.get(SAM_API_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
    except httpx.HTTPError as exc:
        return {
            "status": "error",
            "reason": f"SAM.gov API request failed: {exc}",
            "candidates": [],
        }

    raw_opps = payload.get("opportunitiesData") or []
    candidates: list[dict[str, Any]] = []
    for item in raw_opps[:limit]:
        notice_id = item.get("noticeId", "")
        sol_num = item.get("solicitationNumber", "") or notice_id
        ui_link = item.get("uiLink") or (
            f"https://sam.gov/opp/{notice_id}/view" if notice_id else "https://sam.gov"
        )
        pop = item.get("placeOfPerformance") or {}
        state_obj = pop.get("state") or {}
        state_code = (state_obj.get("code") or "US")[:2].upper()

        agency = (
            item.get("fullParentPathName")
            or item.get("department")
            or "US Federal"
        )
        title = item.get("title") or "Untitled SAM.gov Opportunity"
        set_aside = item.get("typeOfSetAsideDescription") or item.get("typeOfSetAside") or ""
        desc_url = item.get("description") or ""

        summary_parts = [f"SAM.gov notice ({item.get('type', 'Solicitation')})."]
        if set_aside:
            summary_parts.append(f"Set-aside: {set_aside}.")
        if item.get("naicsCode"):
            summary_parts.append(f"NAICS: {item.get('naicsCode')}.")
        if desc_url and not str(desc_url).startswith("http"):
            summary_parts.append(str(desc_url)[:350])

        candidate = ExtractedOpportunityCandidate(
            external_sol_id=sol_num,
            state_code=state_code,
            agency_name=agency[:120],
            title=title[:280],
            opp_type=_map_opp_type(item.get("type", "")),  # type: ignore[arg-type]
            source_url=ui_link,
            document_urls=item.get("resourceLinks") or [],
            posted_date=(item.get("postedDate") or "")[:10],
            due_date=(item.get("responseDeadLine") or "")[:10],
            estimated_value="",
            summary=" ".join(summary_parts),
            matched_keywords=[k for k in query_terms if k.lower() in title.lower()],
        )
        candidates.append(candidate.model_dump())

    return {
        "status": "ok",
        "total_records": payload.get("totalRecords", len(candidates)),
        "candidates": candidates,
    }
