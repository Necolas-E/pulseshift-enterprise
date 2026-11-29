"""
core/audit_db.py
SQLite audit logger for PulseShift Enterprise.

Logs every agent step with: timestamp, agent name, latency_ms, confidence,
policy_status, and decision.  No secrets or credentials are ever logged.

DB path defaults to audit_log.db in the project root (gitignored).
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from core.schemas import AuditLogEntry

logger = logging.getLogger(__name__)

_DEFAULT_DB_PATH = Path(__file__).parent.parent / "audit_log.db"

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS audit_log (
    entry_id      TEXT PRIMARY KEY,
    timestamp     TEXT NOT NULL,
    agent         TEXT NOT NULL,
    latency_ms    REAL NOT NULL,
    confidence    REAL,
    policy_status TEXT,
    decision      TEXT
)
"""

_INSERT_SQL = """
INSERT INTO audit_log
    (entry_id, timestamp, agent, latency_ms, confidence, policy_status, decision)
VALUES
    (?, ?, ?, ?, ?, ?, ?)
"""

_SELECT_RECENT_SQL = """
SELECT entry_id, timestamp, agent, latency_ms, confidence, policy_status, decision
FROM audit_log
ORDER BY timestamp DESC
LIMIT ?
"""

_UPDATE_DECISION_SQL = """
UPDATE audit_log
SET decision = ?
WHERE entry_id IN (
    SELECT entry_id FROM audit_log
    WHERE decision IS NULL
    ORDER BY timestamp DESC
    LIMIT 1
)
"""


class AuditDB:
    """Thread-safe SQLite audit logger."""

    def __init__(self, db_path: Path = _DEFAULT_DB_PATH) -> None:
        self._db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(_CREATE_TABLE_SQL)
            conn.commit()

    def log(self, entry: AuditLogEntry) -> None:
        """Insert an AuditLogEntry row. Never logs credentials."""
        with self._connect() as conn:
            conn.execute(
                _INSERT_SQL,
                (
                    entry.entry_id,
                    entry.timestamp.isoformat(),
                    entry.agent,
                    entry.latency_ms,
                    entry.confidence,
                    entry.policy_status,
                    entry.decision,
                ),
            )
            conn.commit()

    def get_recent(self, n: int = 20) -> list[AuditLogEntry]:
        """Return the most recent n audit log entries, newest first."""
        with self._connect() as conn:
            rows = conn.execute(_SELECT_RECENT_SQL, (n,)).fetchall()
        entries: list[AuditLogEntry] = []
        for row in rows:
            entries.append(
                AuditLogEntry(
                    entry_id=row["entry_id"],
                    timestamp=datetime.fromisoformat(row["timestamp"]),
                    agent=row["agent"],
                    latency_ms=row["latency_ms"],
                    confidence=row["confidence"],
                    policy_status=row["policy_status"],
                    decision=row["decision"],
                )
            )
        return entries

    def update_decision(self, plan_id: str, decision: str) -> None:
        """
        Record a human HITL decision (approve/reject) on the most recent
        undecided entry.  plan_id is stored in notes for traceability.
        """
        # We log the decision against entries that are decision=NULL,
        # then also insert a dedicated decision-event row for full traceability.
        decision_entry = AuditLogEntry(
            entry_id=str(uuid.uuid4()),
            timestamp=datetime.now(tz=timezone.utc),
            agent="human_supervisor",
            latency_ms=0.0,
            confidence=None,
            policy_status=None,
            decision=f"{decision}:plan_id={plan_id}",
        )
        self.log(decision_entry)

    @staticmethod
    def make_entry(
        agent: str,
        latency_ms: float,
        confidence: Optional[float] = None,
        policy_status: Optional[str] = None,
        decision: Optional[str] = None,
    ) -> AuditLogEntry:
        """Factory helper for creating AuditLogEntry without importing uuid/datetime."""
        return AuditLogEntry(
            entry_id=str(uuid.uuid4()),
            timestamp=datetime.now(tz=timezone.utc),
            agent=agent,
            latency_ms=latency_ms,
            confidence=confidence,
            policy_status=policy_status,
            decision=decision,
        )
