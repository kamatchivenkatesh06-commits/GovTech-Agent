"""Verify Google Antigravity SDK LocalAgentConfig & custom tools schema compatibility."""

from __future__ import annotations

from pathlib import Path

from google.antigravity import LocalAgentConfig, types

from govtech_agent.agents.prompts import (
    ASSISTANT_SYSTEM_INSTRUCTIONS,
    DISCOVERY_SYSTEM_INSTRUCTIONS,
    EVALUATOR_SYSTEM_INSTRUCTIONS,
)
from govtech_agent.config import PROJECT_ROOT, Settings
from govtech_agent.schemas import DiscoveredSolicitationBatch, QualificationEvaluationResult
from govtech_agent.storage import Repository, init_db
from govtech_agent.tools import make_research_tools


def test_agy_configs_validate(tmp_path: Path) -> None:
    db_path = tmp_path / "agy_cfg.db"
    init_db(db_path, PROJECT_ROOT / "data")
    repo = Repository(db_path)
    settings = Settings(
        project_root=PROJECT_ROOT,
        db_path=db_path,
        snapshots_dir=tmp_path / "snapshots",
        agy_storage_dir=tmp_path / "agy_storage",
        data_dir=PROJECT_ROOT / "data",
        gemini_api_key="dummy-key-for-config-validation",
        sam_gov_api_key="",
        host="127.0.0.1",
        port=8000,
        gemini_model=None,
    )
    settings.agy_storage_dir.mkdir(parents=True, exist_ok=True)
    tools = make_research_tools(repo, settings)
    assert len(tools) == 3

    discovery_cfg = LocalAgentConfig(
        api_key=settings.gemini_api_key,
        app_data_dir=str(settings.agy_storage_dir.resolve()),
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
        tools=tools[1:],
        response_schema=DiscoveredSolicitationBatch,
        budget_config=types.BudgetConfig(max_model_calls=10, max_tool_calls=20),
    )
    import json

    discovery_schema = json.loads(discovery_cfg.response_schema)  # type: ignore[arg-type]
    assert discovery_schema["title"] == "DiscoveredSolicitationBatch"

    eval_cfg = LocalAgentConfig(
        api_key=settings.gemini_api_key,
        app_data_dir=str(settings.agy_storage_dir.resolve()),
        system_instructions=EVALUATOR_SYSTEM_INSTRUCTIONS,
        capabilities=types.CapabilitiesConfig(enable_subagents=False, enabled_tools=[]),
        response_schema=QualificationEvaluationResult,
    )
    eval_schema = json.loads(eval_cfg.response_schema)  # type: ignore[arg-type]
    assert eval_schema["title"] == "QualificationEvaluationResult"

    assistant_cfg = LocalAgentConfig(
        api_key=settings.gemini_api_key,
        app_data_dir=str(settings.agy_storage_dir.resolve()),
        system_instructions=ASSISTANT_SYSTEM_INSTRUCTIONS,
        tools=tools,
    )
    assert len(assistant_cfg.tools or []) == 3
