"""SQLite repository layer for GovTech-Agent."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse, urlunparse

from govtech_agent.schemas import (
    AlertLevel,
    ConnectorType,
    EnforcementLevel,
    FlagMatchStatus,
    Keyword,
    KeywordCreate,
    KeywordUpdate,
    MatchType,
    Opportunity,
    OpportunityFlag,
    OpportunityUpsert,
    OrgQualification,
    OrgQualificationCreate,
    OrgQualificationUpdate,
    QualificationStatus,
    ResearchSite,
    ResearchSiteCreate,
    ResearchSiteUpdate,
    ScanRun,
    WorkflowStatus,
)
from govtech_agent.storage.db import get_connection, utc_now_iso


def normalize_url(url: str) -> str:
    """Normalize URL for consistent deduplication."""
    raw = url.strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((scheme, netloc, path, "", parsed.query, ""))


class Repository:
    """CRUD and query repository backed by SQLite."""

    def __init__(self, db_path: Path):
        self.db_path = db_path

    def _conn(self) -> sqlite3.Connection:
        return get_connection(self.db_path)

    # ------------------------------------------------------------------
    # Research Sites
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_site(row: sqlite3.Row) -> ResearchSite:
        return ResearchSite(
            id=row["id"],
            state_code=row["state_code"],
            agency_name=row["agency_name"],
            portal_name=row["portal_name"],
            base_url=row["base_url"],
            search_domains=row["search_domains"],
            connector_type=ConnectorType(row["connector_type"]),
            is_active=bool(row["is_active"]),
            notes=row["notes"],
            last_scanned_at=row["last_scanned_at"],
            created_at=row["created_at"],
        )

    def list_sites(
        self, active_only: bool = False, state_code: str | None = None
    ) -> list[ResearchSite]:
        query = "SELECT * FROM research_sites WHERE 1=1"
        params: list[Any] = []
        if active_only:
            query += " AND is_active = 1"
        if state_code:
            query += " AND UPPER(state_code) = UPPER(?)"
            params.append(state_code)
        query += " ORDER BY state_code ASC, agency_name ASC"
        with self._conn() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_site(r) for r in rows]

    def get_site(self, site_id: int) -> Optional[ResearchSite]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM research_sites WHERE id = ?", (site_id,)
            ).fetchone()
        return self._row_to_site(row) if row else None

    def create_site(self, payload: ResearchSiteCreate) -> ResearchSite:
        now = utc_now_iso()
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO research_sites
                (state_code, agency_name, portal_name, base_url, search_domains,
                 connector_type, is_active, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.state_code.upper().strip(),
                    payload.agency_name.strip(),
                    payload.portal_name.strip(),
                    payload.base_url.strip(),
                    payload.search_domains.strip(),
                    payload.connector_type.value,
                    1 if payload.is_active else 0,
                    payload.notes.strip(),
                    now,
                ),
            )
            conn.commit()
            site_id = cur.lastrowid
        site = self.get_site(int(site_id))
        assert site is not None
        return site

    def update_site(self, site_id: int, payload: ResearchSiteUpdate) -> Optional[ResearchSite]:
        existing = self.get_site(site_id)
        if not existing:
            return None
        data = payload.model_dump(exclude_unset=True)
        if "state_code" in data and data["state_code"]:
            data["state_code"] = data["state_code"].upper().strip()
        if "connector_type" in data and data["connector_type"] is not None:
            ct = data["connector_type"]
            data["connector_type"] = ct.value if isinstance(ct, ConnectorType) else ct
        if "is_active" in data and data["is_active"] is not None:
            data["is_active"] = 1 if data["is_active"] else 0

        if not data:
            return existing

        cols = ", ".join(f"{k} = ?" for k in data)
        vals = list(data.values()) + [site_id]
        with self._conn() as conn:
            conn.execute(f"UPDATE research_sites SET {cols} WHERE id = ?", vals)
            conn.commit()
        return self.get_site(site_id)

    def delete_site(self, site_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM research_sites WHERE id = ?", (site_id,))
            conn.commit()
            return cur.rowcount > 0

    def mark_site_scanned(self, site_id: int) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE research_sites SET last_scanned_at = ? WHERE id = ?",
                (utc_now_iso(), site_id),
            )
            conn.commit()

    def import_sites_csv(self, csv_text: str) -> dict[str, int]:
        reader = csv.DictReader(io.StringIO(csv_text))
        added = 0
        skipped = 0
        now = utc_now_iso()
        with self._conn() as conn:
            for row in reader:
                base_url = (row.get("base_url") or "").strip()
                state_code = (row.get("state_code") or "").strip().upper()
                agency_name = (row.get("agency_name") or "").strip()
                portal_name = (row.get("portal_name") or "").strip() or agency_name
                if not base_url or not state_code or not agency_name:
                    skipped += 1
                    continue
                domains = (row.get("search_domains") or "").replace(";", ",").strip()
                connector = (row.get("connector_type") or "web_search").strip()
                active_raw = (row.get("is_active") or "true").strip().lower()
                is_active = 1 if active_raw in {"1", "true", "yes", "y"} else 0
                notes = (row.get("notes") or "").strip()
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO research_sites
                    (state_code, agency_name, portal_name, base_url, search_domains,
                     connector_type, is_active, notes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        state_code,
                        agency_name,
                        portal_name,
                        base_url,
                        domains,
                        connector,
                        is_active,
                        notes,
                        now,
                    ),
                )
                if cur.rowcount > 0:
                    added += 1
                else:
                    skipped += 1
            conn.commit()
        return {"added": added, "skipped": skipped}

    # ------------------------------------------------------------------
    # Keywords
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_keyword(row: sqlite3.Row) -> Keyword:
        return Keyword(
            id=row["id"],
            term=row["term"],
            category=row["category"],
            match_type=MatchType(row["match_type"]),
            synonyms=row["synonyms"],
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
        )

    def list_keywords(self, active_only: bool = False) -> list[Keyword]:
        query = "SELECT * FROM keywords"
        if active_only:
            query += " WHERE is_active = 1"
        query += " ORDER BY match_type ASC, category ASC, term ASC"
        with self._conn() as conn:
            rows = conn.execute(query).fetchall()
        return [self._row_to_keyword(r) for r in rows]

    def get_keyword(self, keyword_id: int) -> Optional[Keyword]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM keywords WHERE id = ?", (keyword_id,)
            ).fetchone()
        return self._row_to_keyword(row) if row else None

    def create_keyword(self, payload: KeywordCreate) -> Keyword:
        now = utc_now_iso()
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO keywords (term, category, match_type, synonyms, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.term.strip(),
                    payload.category.strip(),
                    payload.match_type.value,
                    payload.synonyms.strip(),
                    1 if payload.is_active else 0,
                    now,
                ),
            )
            conn.commit()
            kw_id = cur.lastrowid
        kw = self.get_keyword(int(kw_id))
        assert kw is not None
        return kw

    def update_keyword(self, keyword_id: int, payload: KeywordUpdate) -> Optional[Keyword]:
        existing = self.get_keyword(keyword_id)
        if not existing:
            return None
        data = payload.model_dump(exclude_unset=True)
        if "match_type" in data and data["match_type"] is not None:
            mt = data["match_type"]
            data["match_type"] = mt.value if isinstance(mt, MatchType) else mt
        if "is_active" in data and data["is_active"] is not None:
            data["is_active"] = 1 if data["is_active"] else 0
        if not data:
            return existing
        cols = ", ".join(f"{k} = ?" for k in data)
        vals = list(data.values()) + [keyword_id]
        with self._conn() as conn:
            conn.execute(f"UPDATE keywords SET {cols} WHERE id = ?", vals)
            conn.commit()
        return self.get_keyword(keyword_id)

    def delete_keyword(self, keyword_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM keywords WHERE id = ?", (keyword_id,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Organizational Qualifications
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_qual(row: sqlite3.Row) -> OrgQualification:
        return OrgQualification(
            id=row["id"],
            key=row["key"],
            label=row["label"],
            category=row["category"],
            has_qualification=QualificationStatus(row["has_qualification"]),
            details=row["details"],
            updated_at=row["updated_at"],
        )

    def list_qualifications(self) -> list[OrgQualification]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM org_qualifications ORDER BY category ASC, label ASC"
            ).fetchall()
        return [self._row_to_qual(r) for r in rows]

    def get_qualification(self, qual_id: int) -> Optional[OrgQualification]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM org_qualifications WHERE id = ?", (qual_id,)
            ).fetchone()
        return self._row_to_qual(row) if row else None

    def create_qualification(self, payload: OrgQualificationCreate) -> OrgQualification:
        now = utc_now_iso()
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO org_qualifications
                (key, label, category, has_qualification, details, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.key.strip().lower().replace(" ", "_"),
                    payload.label.strip(),
                    payload.category.strip(),
                    payload.has_qualification.value,
                    payload.details.strip(),
                    now,
                ),
            )
            conn.commit()
            qual_id = cur.lastrowid
        qual = self.get_qualification(int(qual_id))
        assert qual is not None
        return qual

    def update_qualification(
        self, qual_id: int, payload: OrgQualificationUpdate
    ) -> Optional[OrgQualification]:
        existing = self.get_qualification(qual_id)
        if not existing:
            return None
        data = payload.model_dump(exclude_unset=True)
        if "has_qualification" in data and data["has_qualification"] is not None:
            hq = data["has_qualification"]
            data["has_qualification"] = (
                hq.value if isinstance(hq, QualificationStatus) else hq
            )
        if not data:
            return existing
        data["updated_at"] = utc_now_iso()
        cols = ", ".join(f"{k} = ?" for k in data)
        vals = list(data.values()) + [qual_id]
        with self._conn() as conn:
            conn.execute(f"UPDATE org_qualifications SET {cols} WHERE id = ?", vals)
            conn.commit()
        return self.get_qualification(qual_id)

    def delete_qualification(self, qual_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM org_qualifications WHERE id = ?", (qual_id,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Opportunities & Flags
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_flag(row: sqlite3.Row) -> OpportunityFlag:
        return OpportunityFlag(
            id=row["id"],
            opportunity_id=row["opportunity_id"],
            requirement_type=row["requirement_type"],
            org_qual_key=row["org_qual_key"],
            enforcement=EnforcementLevel(row["enforcement"]),
            status=FlagMatchStatus(row["status"]),
            evidence_quote=row["evidence_quote"],
            evidence_source=row["evidence_source"],
            confidence=row["confidence"],
        )

    def _row_to_opportunity(
        self, row: sqlite3.Row, flags: list[OpportunityFlag]
    ) -> Opportunity:
        return Opportunity(
            id=row["id"],
            external_sol_id=row["external_sol_id"],
            state_code=row["state_code"],
            agency_name=row["agency_name"],
            title=row["title"],
            opp_type=row["opp_type"],
            source_url=row["source_url"],
            portal_site_id=row["portal_site_id"],
            posted_date=row["posted_date"],
            due_date=row["due_date"],
            estimated_value=row["estimated_value"],
            summary=row["summary"],
            matched_keywords=json.loads(row["matched_keywords"] or "[]"),
            document_urls=json.loads(row["document_urls"] or "[]"),
            fit_score=row["fit_score"],
            score_breakdown=json.loads(row["score_breakdown"] or "{}"),
            highest_alert_level=AlertLevel(row["highest_alert_level"]),
            has_mandatory_gap=bool(row["has_mandatory_gap"]),
            badge_label=row["badge_label"],
            workflow_status=WorkflowStatus(row["workflow_status"]),
            content_hash=row["content_hash"],
            first_seen_at=row["first_seen_at"],
            last_updated_at=row["last_updated_at"],
            flags=flags,
        )

    def get_opportunity(self, opp_id: int) -> Optional[Opportunity]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM opportunities WHERE id = ?", (opp_id,)
            ).fetchone()
            if not row:
                return None
            flag_rows = conn.execute(
                "SELECT * FROM opportunity_flags WHERE opportunity_id = ? ORDER BY id ASC",
                (opp_id,),
            ).fetchall()
        flags = [self._row_to_flag(fr) for fr in flag_rows]
        return self._row_to_opportunity(row, flags)

    def list_opportunities(
        self,
        *,
        state_code: str | None = None,
        opp_type: str | None = None,
        alert_level: str | None = None,
        workflow_status: str | None = None,
        keyword: str | None = None,
        min_score: int | None = None,
        search: str | None = None,
    ) -> list[Opportunity]:
        query = "SELECT * FROM opportunities WHERE 1=1"
        params: list[Any] = []

        if state_code:
            query += " AND UPPER(state_code) = UPPER(?)"
            params.append(state_code.strip())
        if opp_type:
            query += " AND UPPER(opp_type) = UPPER(?)"
            params.append(opp_type.strip())
        if alert_level:
            query += " AND highest_alert_level = ?"
            params.append(alert_level.strip())
        if workflow_status:
            query += " AND workflow_status = ?"
            params.append(workflow_status.strip())
        if min_score is not None:
            query += " AND fit_score >= ?"
            params.append(min_score)
        if keyword:
            query += " AND matched_keywords LIKE ?"
            params.append(f"%{keyword.strip()}%")
        if search:
            like = f"%{search.strip()}%"
            query += " AND (title LIKE ? OR summary LIKE ? OR agency_name LIKE ? OR external_sol_id LIKE ?)"
            params.extend([like, like, like, like])

        query += " ORDER BY has_mandatory_gap ASC, fit_score DESC, last_updated_at DESC"

        with self._conn() as conn:
            rows = conn.execute(query, params).fetchall()
            if not rows:
                return []
            opp_ids = [r["id"] for r in rows]
            placeholders = ",".join("?" for _ in opp_ids)
            flag_rows = conn.execute(
                f"SELECT * FROM opportunity_flags WHERE opportunity_id IN ({placeholders}) ORDER BY id ASC",
                opp_ids,
            ).fetchall()

        flags_by_opp: dict[int, list[OpportunityFlag]] = {}
        for fr in flag_rows:
            flags_by_opp.setdefault(fr["opportunity_id"], []).append(self._row_to_flag(fr))

        return [
            self._row_to_opportunity(r, flags_by_opp.get(r["id"], [])) for r in rows
        ]

    def upsert_opportunity(self, payload: OpportunityUpsert) -> tuple[Opportunity, bool]:
        """Insert or update an opportunity deduplicated by source_url or (state, sol_id).

        Returns (Opportunity, is_new).
        """
        norm_url = normalize_url(payload.source_url)
        now = utc_now_iso()
        sol_id = payload.external_sol_id.strip()
        state = payload.state_code.upper().strip()

        with self._conn() as conn:
            existing = conn.execute(
                "SELECT id, workflow_status FROM opportunities WHERE source_url = ?",
                (norm_url,),
            ).fetchone()

            if not existing and sol_id:
                existing = conn.execute(
                    """
                    SELECT id, workflow_status FROM opportunities
                    WHERE UPPER(state_code) = ? AND LOWER(external_sol_id) = LOWER(?)
                    """,
                    (state, sol_id),
                ).fetchone()

            matched_kw_json = json.dumps(payload.matched_keywords)
            doc_urls_json = json.dumps(payload.document_urls)
            breakdown_json = json.dumps(payload.score_breakdown)

            if existing:
                opp_id = int(existing["id"])
                conn.execute(
                    """
                    UPDATE opportunities
                    SET external_sol_id = ?, state_code = ?, agency_name = ?, title = ?,
                        opp_type = ?, portal_site_id = ?, posted_date = ?, due_date = ?,
                        estimated_value = ?, summary = ?, matched_keywords = ?,
                        document_urls = ?, fit_score = ?, score_breakdown = ?,
                        highest_alert_level = ?, has_mandatory_gap = ?, badge_label = ?,
                        content_hash = ?, last_updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        sol_id,
                        state,
                        payload.agency_name.strip(),
                        payload.title.strip(),
                        payload.opp_type.strip(),
                        payload.portal_site_id,
                        payload.posted_date.strip(),
                        payload.due_date.strip(),
                        payload.estimated_value.strip(),
                        payload.summary.strip(),
                        matched_kw_json,
                        doc_urls_json,
                        payload.fit_score,
                        breakdown_json,
                        payload.highest_alert_level.value,
                        1 if payload.has_mandatory_gap else 0,
                        payload.badge_label,
                        payload.content_hash,
                        now,
                        opp_id,
                    ),
                )
                is_new = False
            else:
                cur = conn.execute(
                    """
                    INSERT INTO opportunities
                    (external_sol_id, state_code, agency_name, title, opp_type,
                     source_url, portal_site_id, posted_date, due_date, estimated_value,
                     summary, matched_keywords, document_urls, fit_score, score_breakdown,
                     highest_alert_level, has_mandatory_gap, badge_label, workflow_status,
                     content_hash, first_seen_at, last_updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sol_id,
                        state,
                        payload.agency_name.strip(),
                        payload.title.strip(),
                        payload.opp_type.strip(),
                        norm_url,
                        payload.portal_site_id,
                        payload.posted_date.strip(),
                        payload.due_date.strip(),
                        payload.estimated_value.strip(),
                        payload.summary.strip(),
                        matched_kw_json,
                        doc_urls_json,
                        payload.fit_score,
                        breakdown_json,
                        payload.highest_alert_level.value,
                        1 if payload.has_mandatory_gap else 0,
                        payload.badge_label,
                        payload.workflow_status.value,
                        payload.content_hash,
                        now,
                        now,
                    ),
                )
                opp_id = int(cur.lastrowid)
                is_new = True

            conn.execute(
                "DELETE FROM opportunity_flags WHERE opportunity_id = ?", (opp_id,)
            )
            for flag in payload.flags:
                conn.execute(
                    """
                    INSERT INTO opportunity_flags
                    (opportunity_id, requirement_type, org_qual_key, enforcement,
                     status, evidence_quote, evidence_source, confidence)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        opp_id,
                        flag.requirement_type.strip(),
                        flag.org_qual_key.strip(),
                        flag.enforcement.value,
                        flag.status.value,
                        flag.evidence_quote.strip(),
                        flag.evidence_source.strip(),
                        flag.confidence,
                    ),
                )

            conn.commit()

        opp = self.get_opportunity(opp_id)
        assert opp is not None
        return opp, is_new

    def update_opportunity_status(
        self, opp_id: int, workflow_status: WorkflowStatus
    ) -> Optional[Opportunity]:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE opportunities SET workflow_status = ?, last_updated_at = ? WHERE id = ?",
                (workflow_status.value, utc_now_iso(), opp_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
        return self.get_opportunity(opp_id)

    def delete_opportunity(self, opp_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM opportunities WHERE id = ?", (opp_id,))
            conn.commit()
            return cur.rowcount > 0

    def export_opportunities_csv(self, opportunities: list[Opportunity]) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "ID",
                "State",
                "Agency",
                "Solicitation ID",
                "Title",
                "Type",
                "Badge",
                "Fit Score",
                "Mandatory Gap",
                "Posted Date",
                "Due Date",
                "Estimated Value",
                "Matched Keywords",
                "Workflow Status",
                "Source URL",
                "Flags & Evidence",
            ]
        )
        for opp in opportunities:
            flags_summary = " | ".join(
                f"[{f.enforcement.value.upper()}/{f.status.value.upper()}] {f.requirement_type}: {f.evidence_quote}"
                for f in opp.flags
            )
            writer.writerow(
                [
                    opp.id,
                    opp.state_code,
                    opp.agency_name,
                    opp.external_sol_id,
                    opp.title,
                    opp.opp_type,
                    opp.badge_label,
                    opp.fit_score,
                    "Yes" if opp.has_mandatory_gap else "No",
                    opp.posted_date,
                    opp.due_date,
                    opp.estimated_value,
                    ", ".join(opp.matched_keywords),
                    opp.workflow_status.value,
                    opp.source_url,
                    flags_summary,
                ]
            )
        return buf.getvalue()

    def get_dashboard_stats(self) -> dict[str, Any]:
        with self._conn() as conn:
            total_opps = conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]
            mandatory_gaps = conn.execute(
                "SELECT COUNT(*) FROM opportunities WHERE has_mandatory_gap = 1"
            ).fetchone()[0]
            qualified_matches = conn.execute(
                "SELECT COUNT(*) FROM opportunities WHERE highest_alert_level = 'clear'"
            ).fetchone()[0]
            verify_pdf = conn.execute(
                "SELECT COUNT(*) FROM opportunities WHERE highest_alert_level = 'warning'"
            ).fetchone()[0]
            active_sites = conn.execute(
                "SELECT COUNT(*) FROM research_sites WHERE is_active = 1"
            ).fetchone()[0]
            active_keywords = conn.execute(
                "SELECT COUNT(*) FROM keywords WHERE is_active = 1 AND match_type = 'include'"
            ).fetchone()[0]
            pursuing = conn.execute(
                "SELECT COUNT(*) FROM opportunities WHERE workflow_status = 'Pursuing'"
            ).fetchone()[0]
        return {
            "total_opportunities": total_opps,
            "mandatory_gaps": mandatory_gaps,
            "qualified_matches": qualified_matches,
            "verify_pdf": verify_pdf,
            "active_sites": active_sites,
            "active_keywords": active_keywords,
            "pursuing_count": pursuing,
        }

    # ------------------------------------------------------------------
    # Scan Runs
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_scan(row: sqlite3.Row) -> ScanRun:
        return ScanRun(
            id=row["id"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            sites_scanned=row["sites_scanned"],
            new_found=row["new_found"],
            updated_found=row["updated_found"],
            manual_check_flags=row["manual_check_flags"],
            status=row["status"],
            scope_summary=row["scope_summary"],
            error_summary=row["error_summary"],
        )

    def create_scan_run(self, scope_summary: str) -> ScanRun:
        now = utc_now_iso()
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO scan_runs (started_at, status, scope_summary)
                VALUES (?, 'running', ?)
                """,
                (now, scope_summary),
            )
            conn.commit()
            scan_id = int(cur.lastrowid)
        scan = self.get_scan_run(scan_id)
        assert scan is not None
        return scan

    def finish_scan_run(
        self,
        scan_id: int,
        *,
        status: str,
        sites_scanned: int,
        new_found: int,
        updated_found: int,
        manual_check_flags: int,
        error_summary: str = "",
    ) -> Optional[ScanRun]:
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE scan_runs
                SET finished_at = ?, status = ?, sites_scanned = ?,
                    new_found = ?, updated_found = ?, manual_check_flags = ?,
                    error_summary = ?
                WHERE id = ?
                """,
                (
                    utc_now_iso(),
                    status,
                    sites_scanned,
                    new_found,
                    updated_found,
                    manual_check_flags,
                    error_summary,
                    scan_id,
                ),
            )
            conn.commit()
        return self.get_scan_run(scan_id)

    def get_scan_run(self, scan_id: int) -> Optional[ScanRun]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM scan_runs WHERE id = ?", (scan_id,)
            ).fetchone()
        return self._row_to_scan(row) if row else None

    def list_scan_runs(self, limit: int = 20) -> list[ScanRun]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM scan_runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_scan(r) for r in rows]
