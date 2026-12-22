"""Command-line entry point for GovTech-Agent."""

from __future__ import annotations

import argparse
import asyncio
import json

import uvicorn

from govtech_agent.agents import run_research_scan
from govtech_agent.config import get_settings
from govtech_agent.schemas import ScanRequest
from govtech_agent.storage import Repository, init_db


def main() -> None:
    parser = argparse.ArgumentParser(description="GovTech-Agent CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_cmd = sub.add_parser("serve", help="Start the FastAPI web dashboard")
    serve_cmd.add_argument("--host", default=None)
    serve_cmd.add_argument("--port", type=int, default=None)

    scan_cmd = sub.add_parser("scan", help="Run an opportunity research scan")
    scan_cmd.add_argument("--state", action="append", default=[], help="Filter by state code (e.g. GA)")
    scan_cmd.add_argument("--max-results", type=int, default=10)

    sub.add_parser("init-db", help="Initialize SQLite database and seed defaults")

    args = parser.parse_args()
    settings = get_settings()

    if args.command == "init-db":
        init_db(settings.db_path, settings.data_dir)
        print(f"Database initialized at {settings.db_path}")
        return

    if args.command == "serve":
        host = args.host or settings.host
        port = args.port or settings.port
        uvicorn.run("govtech_agent.api.app:app", host=host, port=port, reload=False)
        return

    if args.command == "scan":
        init_db(settings.db_path, settings.data_dir)
        repo = Repository(settings.db_path)
        req = ScanRequest(state_codes=args.state, max_results_per_site=args.max_results)
        result = asyncio.run(run_research_scan(repo, settings, req))
        print(json.dumps(result.model_dump(), indent=2))


if __name__ == "__main__":
    main()
