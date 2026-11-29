"""
api/main.py
PulseShift Enterprise — FastAPI backend.

Endpoints:
  POST /optimize-rebalance  → CommanderBrief
  POST /audit-policy        → PolicyAuditResult
  POST /approve-plan        → ConfidenceGateResult (updated)
  GET  /health              → {"status": "ok", "version": "0.1.0"}
  GET  /audit-recent        → list[AuditLogEntry]

OpenAPI 3.0 metadata structured for IBM watsonx Orchestrate import.
Handlers are intentionally thin — all logic lives in agents/core modules.
No secrets logged or returned in any response.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from agents.policy_guard import PolicyGuard
from agents.shift_commander import ShiftCommander
from core import confidence_gate
from core.audit_db import AuditDB
from core.schemas import (
    ApprovalRequest,
    AuditLogEntry,
    AuditPolicyRequest,
    CommanderBrief,
    ConfidenceGateResult,
    HospitalEvent,
    OptimizeRequest,
    PolicyAuditResult,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App instance
# ---------------------------------------------------------------------------

app = FastAPI(
    title="PulseShift Enterprise",
    version="0.1.0",
    description=(
        "Neuro-symbolic multi-agent AI system for hospital operational logistics "
        "(synthetic data only — zero real patient PII). "
        "Exposes rebalance optimization, SOP policy auditing, and HITL approval "
        "workflows compatible with IBM watsonx Orchestrate."
    ),
    servers=[{"url": "http://localhost:8000"}],
)

# Module-level singletons (lazy-initialised on first request to avoid DB
# creation at import time during testing when a custom db_path is used)
_commander: ShiftCommander | None = None
_guard: PolicyGuard | None = None
_db: AuditDB | None = None


def _get_commander() -> ShiftCommander:
    global _commander
    if _commander is None:
        _commander = ShiftCommander()
    return _commander


def _get_guard() -> PolicyGuard:
    global _guard
    if _guard is None:
        _guard = PolicyGuard()
    return _guard


def _get_db() -> AuditDB:
    global _db
    if _db is None:
        _db = AuditDB()
    return _db


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.post(
    "/optimize-rebalance",
    response_model=CommanderBrief,
    operation_id="optimize_rebalance",
    summary="Optimize nurse and equipment reallocation for a hospital disruption event",
    tags=["Optimization"],
)
def optimize_rebalance(body: OptimizeRequest) -> CommanderBrief:
    """
    Accepts a HospitalEvent describing a surge or disruption.
    Runs the QUBO solver, SOP policy audit, confidence gate, and brief generation.
    Returns a CommanderBrief with the governed reallocation plan.
    """
    try:
        brief = _get_commander().run(body.event, solver_mode=body.solver_mode)
        return brief
    except Exception as exc:
        logger.error("optimize_rebalance failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Optimization pipeline error.") from exc


@app.post(
    "/audit-policy",
    response_model=PolicyAuditResult,
    operation_id="audit_policy",
    summary="Audit a rebalance plan against hospital SOP rules",
    tags=["Policy"],
)
def audit_policy(body: AuditPolicyRequest) -> PolicyAuditResult:
    """
    Audits a candidate RebalancePlan against the hospital_ops_sop.md rules.
    Returns PolicyAuditResult with violation details and policy_status.
    Returns INSUFFICIENT_POLICY_DATA for out-of-scope (clinical) queries.
    """
    try:
        result = _get_guard().audit(body.plan, body.event)
        return result
    except Exception as exc:
        logger.error("audit_policy failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Policy audit error.") from exc


@app.post(
    "/approve-plan",
    response_model=ConfidenceGateResult,
    operation_id="approve_plan",
    summary="Human supervisor approve or reject a PENDING_HUMAN_APPROVAL plan",
    tags=["HITL"],
)
def approve_plan(request: ApprovalRequest) -> ConfidenceGateResult:
    """
    Records a human supervisor's approve/reject decision for a plan that
    was escalated to PENDING_HUMAN_APPROVAL.
    Returns an updated ConfidenceGateResult reflecting the decision.
    """
    try:
        db = _get_db()
        db.update_decision(request.plan_id, request.decision.value)
        # Return a gate result reflecting the supervisor's decision
        from core.schemas import ConfidenceStatus
        status = (
            ConfidenceStatus.APPROVED
            if request.decision.value == "approve"
            else ConfidenceStatus.PENDING_HUMAN_APPROVAL
        )
        return ConfidenceGateResult(
            plan_id=request.plan_id,
            confidence=1.0 if status == ConfidenceStatus.APPROVED else 0.0,
            status=status,
            reasons=[
                f"Human supervisor '{request.supervisor_id}' "
                f"{'approved' if status == ConfidenceStatus.APPROVED else 'rejected'} plan."
            ],
        )
    except Exception as exc:
        logger.error("approve_plan failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Approval processing error.") from exc


@app.get(
    "/health",
    operation_id="health_check",
    summary="Health check",
    tags=["System"],
)
def health_check() -> dict:
    """Returns service health status and version."""
    return {"status": "ok", "version": "0.1.0"}


@app.get(
    "/audit-recent",
    response_model=list[AuditLogEntry],
    operation_id="audit_recent",
    summary="Retrieve recent audit log entries",
    tags=["Audit"],
)
def audit_recent(n: int = 20) -> list[AuditLogEntry]:
    """Returns the most recent n audit log entries from SQLite, newest first."""
    try:
        return _get_db().get_recent(n)
    except Exception as exc:
        logger.error("audit_recent failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Audit log retrieval error.") from exc
