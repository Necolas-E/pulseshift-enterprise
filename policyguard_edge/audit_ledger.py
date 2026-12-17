from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from policyguard_edge.schemas import GovernanceVerdict

GENESIS_HASH = "0" * 64


class HashChainedAuditLedger:
    """
    Single-host tamper-evident SQLite audit ledger using WAL mode,
    busy_timeout=5000, BEGIN IMMEDIATE write locks, and a SHA-256 hash chain.
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp_utc TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    approved INTEGER NOT NULL,
                    requires_hitl INTEGER NOT NULL,
                    tier0_failsafe_active INTEGER NOT NULL,
                    reasons_json TEXT NOT NULL,
                    brief_json TEXT,
                    prev_hash TEXT NOT NULL,
                    row_hash TEXT NOT NULL
                );
                """
            )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    @staticmethod
    def _compute_row_hash(
        *,
        timestamp_utc: str,
        request_id: str,
        decision: str,
        approved: bool,
        requires_hitl: bool,
        tier0_failsafe_active: bool,
        reasons_json: str,
        brief_json: str | None,
        prev_hash: str,
    ) -> str:
        canonical = json.dumps(
            {
                "timestamp_utc": timestamp_utc,
                "request_id": request_id,
                "decision": decision,
                "approved": bool(approved),
                "requires_hitl": bool(requires_hitl),
                "tier0_failsafe_active": bool(tier0_failsafe_active),
                "reasons_json": reasons_json,
                "brief_json": brief_json,
                "prev_hash": prev_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def record(self, verdict: GovernanceVerdict) -> str:
        """Append a GovernanceVerdict atomically and return its SHA-256 row_hash."""
        timestamp_utc = datetime.now(timezone.utc).isoformat()
        reasons_json = json.dumps(verdict.reasons, sort_keys=True)
        brief_json = (
            verdict.brief.model_dump_json() if verdict.brief is not None else None
        )

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            last = conn.execute(
                "SELECT row_hash FROM audit_events ORDER BY id DESC LIMIT 1;"
            ).fetchone()
            prev_hash = last["row_hash"] if last is not None else GENESIS_HASH

            row_hash = self._compute_row_hash(
                timestamp_utc=timestamp_utc,
                request_id=verdict.request_id,
                decision=verdict.decision,
                approved=verdict.approved,
                requires_hitl=verdict.requires_hitl,
                tier0_failsafe_active=verdict.tier0_failsafe_active,
                reasons_json=reasons_json,
                brief_json=brief_json,
                prev_hash=prev_hash,
            )

            conn.execute(
                """
                INSERT INTO audit_events (
                    timestamp_utc,
                    request_id,
                    decision,
                    approved,
                    requires_hitl,
                    tier0_failsafe_active,
                    reasons_json,
                    brief_json,
                    prev_hash,
                    row_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    timestamp_utc,
                    verdict.request_id,
                    verdict.decision,
                    int(verdict.approved),
                    int(verdict.requires_hitl),
                    int(verdict.tier0_failsafe_active),
                    reasons_json,
                    brief_json,
                    prev_hash,
                    row_hash,
                ),
            )
            conn.execute("COMMIT;")
            return row_hash
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def verify_chain(self) -> bool:
        """Recompute and verify every link in audit_events from genesis to tip."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT
                    timestamp_utc,
                    request_id,
                    decision,
                    approved,
                    requires_hitl,
                    tier0_failsafe_active,
                    reasons_json,
                    brief_json,
                    prev_hash,
                    row_hash
                FROM audit_events
                ORDER BY id ASC;
                """
            ).fetchall()
        finally:
            conn.close()

        expected_prev = GENESIS_HASH
        for row in rows:
            if row["prev_hash"] != expected_prev:
                return False
            recomputed = self._compute_row_hash(
                timestamp_utc=row["timestamp_utc"],
                request_id=row["request_id"],
                decision=row["decision"],
                approved=bool(row["approved"]),
                requires_hitl=bool(row["requires_hitl"]),
                tier0_failsafe_active=bool(row["tier0_failsafe_active"]),
                reasons_json=row["reasons_json"],
                brief_json=row["brief_json"],
                prev_hash=row["prev_hash"],
            )
            if recomputed != row["row_hash"]:
                return False
            expected_prev = row["row_hash"]
        return True

    def export_events(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM audit_events ORDER BY id ASC;"
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
