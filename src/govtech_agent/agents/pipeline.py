"""Google Antigravity SDK multi-agent discovery and qualification evaluation pipeline."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from google.antigravity import Agent, LocalAgentConfig, types

from govtech_agent.agents.prompts import (
    ASSISTANT_SYSTEM_INSTRUCTIONS,
    DISCOVERY_SYSTEM_INSTRUCTIONS,
    EVALUATOR_SYSTEM_INSTRUCTIONS,
)
from govtech_agent.config import Settings
from govtech_agent.connectors import fetch_url_content
from govtech_agent.schemas import (
    AlertLevel,
    ConnectorType,
    DiscoveredSolicitationBatch,
    ExtractedOpportunityCandidate,
    Keyword,
    MatchType,
    OpportunityUpsert,
    OrgQualification,
    QualificationEvaluationResult,
    ResearchSite,
    ScanRequest,
    ScanRun,
)
from govtech_agent.scoring import build_opportunity_upsert_from_evaluation
from govtech_agent.storage import Repository
from govtech_agent.tools import make_research_tools

logger = logging.getLogger(__name__)


def _require_gemini_key(settings: Settings) -> None:
    if not settings.gemini_api_key or settings.gemini_api_key == "your_gemini_api_key_here":
        raise RuntimeError(
            "GEMINI_API_KEY is missing. Set it in .env (get one at "
            "https://aistudio.google.com/app/api-keys)."
        )


def _base_agent_kwargs(settings: Settings) -> dict[str, Any]:
    settings.agy_storage_dir.mkdir(parents=True, exist_ok=True)
    kwargs: dict[str, Any] = {
        "api_key": settings.gemini_api_key,
        "app_data_dir": str(settings.agy_storage_dir.resolve()),
    }
    if settings.gemini_model:
        kwargs["model"] = settings.gemini_model
    return kwargs


async def discover_for_site(
    site: ResearchSite,
    include_keywords: list[Keyword],
    exclude_keywords: list[Keyword],
    settings: Settings,
    repo: Repository,
    max_results: int = 10,
) -> DiscoveredSolicitationBatch:
    """Run an AGY Discovery Agent scoped to one research site and active keywords."""
    _require_gemini_key(settings)
    custom_tools = make_research_tools(repo, settings)
    # Keep only fetch + sam_gov tools on discovery agent
    discovery_tools = [
        t
        for t in custom_tools
        if t.__name__ in {"fetch_and_parse_solicitation_url", "query_sam_gov_opportunities"}
    ]

    config = LocalAgentConfig(
        **_base_agent_kwargs(settings),
        system_instructions=DISCOVERY_SYSTEM_INSTRUCTIONS,
        capabilities=types.CapabilitiesConfig(
            enable_subagents=False,
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
            enabled_tools=[
                types.BuiltinTools.SEARCH_WEB,
                types.BuiltinTools.READ_URL_CONTENT,
                types.BuiltinTools.VIEW_FILE,
            ],
        ),
        tools=discovery_tools,
        response_schema=DiscoveredSolicitationBatch,
        budget_config=types.BudgetConfig(
            max_model_calls=10,
            max_tool_calls=20,
            max_total_tokens=140_000,
        ),
    )

    kw_payload = [
        {"term": k.term, "category": k.category, "synonyms": k.synonyms}
        for k in include_keywords
    ]
    ex_payload = [
        {"term": k.term, "synonyms": k.synonyms}
        for k in exclude_keywords
    ]

    prompt = (
        f"Research official IT & Software RFP/RFQ/RFI opportunities for this target source:\n"
        f"- State: {site.state_code}\n"
        f"- Agency: {site.agency_name}\n"
        f"- Portal: {site.portal_name}\n"
        f"- Base URL: {site.base_url}\n"
        f"- Search Domains: {site.search_domains or site.base_url}\n"
        f"- Connector Type: {site.connector_type.value}\n"
        f"- Max Results: {max_results}\n\n"
        f"Active Include Keywords:\n{json.dumps(kw_payload, indent=2)}\n\n"
        f"Exclude Keywords (filter out matches):\n{json.dumps(ex_payload, indent=2)}\n\n"
        f"Find currently active or recently posted relevant solicitations on the official domain(s). "
        f"If the portal blocks scraping or requires login, record that clearly."
    )

    async with Agent(config=config) as agent:
        response = await agent.chat(prompt)
        data = await response.structured_output()
        if data:
            return DiscoveredSolicitationBatch.model_validate(data)
        return DiscoveredSolicitationBatch(
            manual_review_notes=[f"No structured discovery output returned for {site.portal_name}."]
        )


async def evaluate_candidate_solicitation(
    candidate: ExtractedOpportunityCandidate,
    site: ResearchSite,
    org_qualifications: list[OrgQualification],
    settings: Settings,
) -> OpportunityUpsert:
    """Fetch public page/PDF details and run the AGY Qualification Evaluator Agent."""
    _require_gemini_key(settings)

    fetched_main = await fetch_url_content(
        candidate.source_url, snapshots_dir=settings.snapshots_dir
    )

    pdf_urls = list(candidate.document_urls)
    for link in fetched_main.document_links:
        if link not in pdf_urls and ".pdf" in link.lower():
            pdf_urls.append(link)

    pdf_sections: list[str] = []
    pdf_snippets: list[str] = []
    for pdf_url in pdf_urls[:2]:
        pdf_doc = await fetch_url_content(pdf_url, snapshots_dir=settings.snapshots_dir)
        if not pdf_doc.blocked and pdf_doc.text:
            pdf_sections.append(f"=== PDF: {pdf_url} ({pdf_doc.page_count} pages) ===\n{pdf_doc.text[:16000]}")
            pdf_snippets.extend(pdf_doc.qualification_snippets)

    portal_blocked = candidate.portal_blocked_or_login_required or fetched_main.blocked

    org_profile_json = json.dumps(
        [
            {
                "key": q.key,
                "label": q.label,
                "category": q.category,
                "has_qualification": q.has_qualification.value,
                "details": q.details,
            }
            for q in org_qualifications
        ],
        indent=2,
    )

    eval_config = LocalAgentConfig(
        **_base_agent_kwargs(settings),
        system_instructions=EVALUATOR_SYSTEM_INSTRUCTIONS,
        capabilities=types.CapabilitiesConfig(
            enable_subagents=False,
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
            enabled_tools=[],
        ),
        response_schema=QualificationEvaluationResult,
        budget_config=types.BudgetConfig(
            max_model_calls=4,
            max_tool_calls=0,
            max_total_tokens=90_000,
        ),
    )

    combined_snippets = list(
        dict.fromkeys(fetched_main.qualification_snippets + pdf_snippets)
    )

    eval_prompt = (
        f"Evaluate this solicitation against our Organizational Qualifications Profile.\n\n"
        f"Candidate Metadata:\n{candidate.model_dump_json(indent=2)}\n\n"
        f"Portal Blocked/Login Required: {portal_blocked} "
        f"({candidate.block_reason or fetched_main.block_reason})\n\n"
        f"Organizational Qualifications Profile:\n{org_profile_json}\n\n"
        f"Highlighted Qualification Snippets Detected:\n"
        f"{json.dumps(combined_snippets[:25], indent=2)}\n\n"
        f"Webpage Excerpt ({fetched_main.url}):\n{fetched_main.text[:12000]}\n\n"
        f"Attached PDF Excerpts:\n" + ("\n\n".join(pdf_sections) if pdf_sections else "(No public PDF parsed)")
    )

    async with Agent(config=eval_config) as agent:
        response = await agent.chat(eval_prompt)
        data = await response.structured_output()

    if data:
        evaluation = QualificationEvaluationResult.model_validate(data)
    else:
        evaluation = QualificationEvaluationResult(
            relevance_score=25,
            summary=candidate.summary,
            opp_type=candidate.opp_type,
            external_sol_id=candidate.external_sol_id,
            posted_date=candidate.posted_date,
            due_date=candidate.due_date,
            estimated_value=candidate.estimated_value,
            eligibility_summary_missing_on_page=True,
            flags=[],
        )

    if not pdf_sections and not fetched_main.qualification_snippets:
        evaluation.eligibility_summary_missing_on_page = True

    return build_opportunity_upsert_from_evaluation(
        state_code=candidate.state_code or site.state_code,
        agency_name=candidate.agency_name or site.agency_name,
        title=candidate.title,
        source_url=candidate.source_url,
        portal_site_id=site.id,
        matched_keywords=candidate.matched_keywords,
        document_urls=pdf_urls,
        content_hash=fetched_main.content_hash,
        evaluation=evaluation,
        org_qualifications=org_qualifications,
        portal_blocked=portal_blocked,
    )


async def run_research_scan(
    repo: Repository,
    settings: Settings,
    request: ScanRequest,
    scan_id: int | None = None,
) -> ScanRun:
    """Execute the end-to-end discovery & evaluation scan across selected sites."""
    _require_gemini_key(settings)

    all_active_sites = repo.list_sites(active_only=True)
    sites = all_active_sites
    if request.site_ids:
        id_set = set(request.site_ids)
        sites = [s for s in sites if s.id in id_set]
    if request.state_codes:
        st_set = {s.upper().strip() for s in request.state_codes if s.strip()}
        sites = [s for s in sites if s.state_code.upper() in st_set]

    keywords = repo.list_keywords(active_only=True)
    include_kw = [k for k in keywords if k.match_type == MatchType.INCLUDE]
    if request.keyword_terms:
        wanted = {t.lower().strip() for t in request.keyword_terms if t.strip()}
        include_kw = [k for k in include_kw if k.term.lower() in wanted] or include_kw
    exclude_kw = [k for k in keywords if k.match_type == MatchType.EXCLUDE]
    org_quals = repo.list_qualifications()

    scope_desc = (
        f"{len(sites)} site(s) across states: "
        + (", ".join(sorted({s.state_code for s in sites})) or "none")
    )
    if scan_id is None:
        scan = repo.create_scan_run(scope_desc)
        scan_id = scan.id

    sites_scanned = 0
    new_found = 0
    updated_found = 0
    manual_check_flags = 0
    errors: list[str] = []

    try:
        for site in sites:
            if site.connector_type == ConnectorType.MANUAL_REVIEW:
                manual_check_flags += 1
                repo.mark_site_scanned(site.id)
                sites_scanned += 1
                continue

            try:
                batch = await discover_for_site(
                    site=site,
                    include_keywords=include_kw,
                    exclude_keywords=exclude_kw,
                    settings=settings,
                    repo=repo,
                    max_results=request.max_results_per_site,
                )
            except Exception as exc:
                logger.exception("Discovery failed for site %s", site.portal_name)
                errors.append(f"{site.state_code} ({site.portal_name}): {exc}")
                continue

            sites_scanned += 1
            repo.mark_site_scanned(site.id)

            if batch.manual_review_notes:
                manual_check_flags += len(batch.manual_review_notes)

            # Evaluate discovered candidates with bounded concurrency
            sem = asyncio.Semaphore(3)

            async def _eval_and_save(cand: ExtractedOpportunityCandidate, target_site: ResearchSite) -> tuple[bool, bool]:
                async with sem:
                    upsert_payload = await evaluate_candidate_solicitation(
                        candidate=cand,
                        site=target_site,
                        org_qualifications=org_quals,
                        settings=settings,
                    )
                    _, is_new = repo.upsert_opportunity(upsert_payload)
                    is_manual = upsert_payload.badge_label == "MANUAL PORTAL"
                    return is_new, is_manual

            results = await asyncio.gather(
                *[_eval_and_save(c, site) for c in batch.candidates[: request.max_results_per_site]],
                return_exceptions=True,
            )

            for item in results:
                if isinstance(item, Exception):
                    errors.append(f"{site.state_code} eval error: {item}")
                else:
                    is_new, is_manual = item
                    if is_new:
                        new_found += 1
                    else:
                        updated_found += 1
                    if is_manual:
                        manual_check_flags += 1

        final_status = "completed_with_errors" if errors and sites_scanned > 0 else ("failed" if errors else "completed")
        finished = repo.finish_scan_run(
            scan_id,
            status=final_status,
            sites_scanned=sites_scanned,
            new_found=new_found,
            updated_found=updated_found,
            manual_check_flags=manual_check_flags,
            error_summary="; ".join(errors[:5]),
        )
        assert finished is not None
        return finished
    except Exception as exc:
        logger.exception("Scan run %s aborted", scan_id)
        finished = repo.finish_scan_run(
            scan_id,
            status="failed",
            sites_scanned=sites_scanned,
            new_found=new_found,
            updated_found=updated_found,
            manual_check_flags=manual_check_flags,
            error_summary=str(exc),
        )
        assert finished is not None
        return finished


async def ask_research_assistant(
    message: str,
    repo: Repository,
    settings: Settings,
) -> str:
    """Run an ad-hoc interactive query via the Google Antigravity SDK Assistant Agent."""
    _require_gemini_key(settings)
    tools = make_research_tools(repo, settings)
    config = LocalAgentConfig(
        **_base_agent_kwargs(settings),
        system_instructions=ASSISTANT_SYSTEM_INSTRUCTIONS,
        capabilities=types.CapabilitiesConfig(
            enable_subagents=False,
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
            enabled_tools=[
                types.BuiltinTools.SEARCH_WEB,
                types.BuiltinTools.READ_URL_CONTENT,
            ],
        ),
        tools=tools,
        budget_config=types.BudgetConfig(
            max_model_calls=8,
            max_tool_calls=15,
            max_total_tokens=100_000,
        ),
    )

    async with Agent(config=config) as agent:
        response = await agent.chat(message)
        return await response.text()
