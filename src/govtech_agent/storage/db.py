"""SQLite database initialization and idempotent seeding."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS research_sites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    state_code TEXT NOT NULL,
    agency_name TEXT NOT NULL,
    portal_name TEXT NOT NULL,
    base_url TEXT NOT NULL UNIQUE,
    search_domains TEXT NOT NULL DEFAULT '',
    connector_type TEXT NOT NULL DEFAULT 'web_search',
    is_active INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    last_scanned_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS keywords (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    term TEXT NOT NULL COLLATE NOCASE UNIQUE,
    category TEXT NOT NULL DEFAULT 'General',
    match_type TEXT NOT NULL DEFAULT 'include',
    synonyms TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS org_qualifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'certification',
    has_qualification TEXT NOT NULL DEFAULT 'no',
    details TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_sol_id TEXT NOT NULL DEFAULT '',
    state_code TEXT NOT NULL,
    agency_name TEXT NOT NULL,
    title TEXT NOT NULL,
    opp_type TEXT NOT NULL DEFAULT 'RFP',
    source_url TEXT NOT NULL UNIQUE,
    portal_site_id INTEGER REFERENCES research_sites(id) ON DELETE SET NULL,
    posted_date TEXT NOT NULL DEFAULT '',
    due_date TEXT NOT NULL DEFAULT '',
    estimated_value TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    matched_keywords TEXT NOT NULL DEFAULT '[]',
    document_urls TEXT NOT NULL DEFAULT '[]',
    fit_score INTEGER NOT NULL DEFAULT 0,
    score_breakdown TEXT NOT NULL DEFAULT '{}',
    highest_alert_level TEXT NOT NULL DEFAULT 'info',
    has_mandatory_gap INTEGER NOT NULL DEFAULT 0,
    badge_label TEXT NOT NULL DEFAULT 'VERIFY IN PDF',
    workflow_status TEXT NOT NULL DEFAULT 'New',
    content_hash TEXT NOT NULL DEFAULT '',
    first_seen_at TEXT NOT NULL,
    last_updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_opportunities_state ON opportunities(state_code);
CREATE INDEX IF NOT EXISTS idx_opportunities_alert ON opportunities(highest_alert_level);
CREATE INDEX IF NOT EXISTS idx_opportunities_score ON opportunities(fit_score DESC);
CREATE INDEX IF NOT EXISTS idx_opportunities_sol_id ON opportunities(state_code, external_sol_id);

CREATE TABLE IF NOT EXISTS opportunity_flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id INTEGER NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
    requirement_type TEXT NOT NULL,
    org_qual_key TEXT NOT NULL DEFAULT '',
    enforcement TEXT NOT NULL DEFAULT 'unknown',
    status TEXT NOT NULL DEFAULT 'verify_pdf',
    evidence_quote TEXT NOT NULL DEFAULT '',
    evidence_source TEXT NOT NULL DEFAULT '',
    confidence TEXT NOT NULL DEFAULT 'medium'
);

CREATE INDEX IF NOT EXISTS idx_flags_opportunity ON opportunity_flags(opportunity_id);

CREATE TABLE IF NOT EXISTS scan_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    sites_scanned INTEGER NOT NULL DEFAULT 0,
    new_found INTEGER NOT NULL DEFAULT 0,
    updated_found INTEGER NOT NULL DEFAULT 0,
    manual_check_flags INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    scope_summary TEXT NOT NULL DEFAULT '',
    error_summary TEXT NOT NULL DEFAULT ''
);
"""


def get_connection(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path, data_dir: Path | None = None) -> None:
    """Create tables if needed and seed starter rows when tables are empty."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        if data_dir is not None and data_dir.exists():
            seed_if_empty(conn, data_dir)
    finally:
        conn.close()


def seed_if_empty(conn: sqlite3.Connection, data_dir: Path) -> None:
    """Populate starter sites, keywords, and org qualifications if empty."""
    now = utc_now_iso()

    sites_count = conn.execute("SELECT COUNT(*) FROM research_sites").fetchone()[0]
    sites_file = data_dir / "seed_sites.json"
    if sites_count == 0 and sites_file.exists():
        sites = json.loads(sites_file.read_text(encoding="utf-8"))
        for item in sites:
            conn.execute(
                """
                INSERT OR IGNORE INTO research_sites
                (state_code, agency_name, portal_name, base_url, search_domains,
                 connector_type, is_active, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["state_code"].upper(),
                    item["agency_name"],
                    item["portal_name"],
                    item["base_url"].strip(),
                    item.get("search_domains", ""),
                    item.get("connector_type", "web_search"),
                    1 if item.get("is_active", True) else 0,
                    item.get("notes", ""),
                    now,
                ),
            )

    kw_count = conn.execute("SELECT COUNT(*) FROM keywords").fetchone()[0]
    kw_file = data_dir / "seed_keywords.json"
    if kw_count == 0 and kw_file.exists():
        keywords = json.loads(kw_file.read_text(encoding="utf-8"))
        for item in keywords:
            conn.execute(
                """
                INSERT OR IGNORE INTO keywords
                (term, category, match_type, synonyms, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    item["term"].strip(),
                    item.get("category", "General"),
                    item.get("match_type", "include"),
                    item.get("synonyms", ""),
                    1 if item.get("is_active", True) else 0,
                    now,
                ),
            )

    qual_count = conn.execute("SELECT COUNT(*) FROM org_qualifications").fetchone()[0]
    qual_file = data_dir / "seed_org_profile.json"
    if qual_count == 0 and qual_file.exists():
        quals = json.loads(qual_file.read_text(encoding="utf-8"))
        for item in quals:
            conn.execute(
                """
                INSERT OR IGNORE INTO org_qualifications
                (key, label, category, has_qualification, details, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    item["key"].strip(),
                    item["label"].strip(),
                    item.get("category", "certification"),
                    item.get("has_qualification", "no"),
                    item.get("details", ""),
                    now,
                ),
            )

    conn.commit()
