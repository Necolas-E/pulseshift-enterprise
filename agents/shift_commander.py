"""
agents/shift_commander.py
ShiftCommander — Supervisor Agent for PulseShift Enterprise.

Orchestrates the full pipeline:
  1. Solve: QUBO rebalance via core.solver
  2. Audit: SOP check via PolicyGuard
  3. Gate:  Confidence scoring via core.confidence_gate
  4. Brief: Plain-language summary via IBM Granite (or deterministic local fallback)

Credentials are loaded at runtime from environment variables ONLY.
No secrets are hardcoded, logged, or returned in any response.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Optional

from dotenv import load_dotenv

from agents.policy_guard import PolicyGuard
from core import audit_db as _audit_mod
from core import confidence_gate
from core import solver
from core.audit_db import AuditDB
from core.schemas import (
    CommanderBrief,
    ConfidenceGateResult,
    HospitalEvent,
    LlmSource,
    PolicyAuditResult,
    RebalancePlan,
)

load_dotenv()  # no-op if .env is absent; never raises

logger = logging.getLogger(__name__)

_GRANITE_MODEL = "ibm/granite-3-8b-instruct"


# ---------------------------------------------------------------------------
# watsonx client loader
# ---------------------------------------------------------------------------

def _load_watsonx_client():  # type: ignore[return]
    """
    Attempt to build an ibm-watsonx-ai ModelInference client.
    Returns the client on success, None on any failure (missing env vars,
    import error, auth error, network error).
    Never raises; never prints credentials to stdout/stderr.
    """
    api_key = os.getenv("WATSONX_API_KEY", "").strip()
    project_id = os.getenv("WATSONX_PROJECT_ID", "").strip()
    url = os.getenv("WATSONX_URL", "https://us-south.ml.cloud.ibm.com").strip()

    if not api_key or not project_id:
        logger.info("watsonx credentials absent — using local fallback.")
        return None

    try:
        from ibm_watsonx_ai import APIClient, Credentials  # type: ignore[import]
        from ibm_watsonx_ai.foundation_models import ModelInference  # type: ignore[import]

        credentials = Credentials(url=url, api_key=api_key)
        client = APIClient(credentials=credentials)
        model = ModelInference(
            model_id=_GRANITE_MODEL,
            api_client=client,
            project_id=project_id,
        )
        logger.info("watsonx client initialised (Granite remote).")
        return model
    except Exception:
        # Auth failure, network error, import error — all fall back silently.
        logger.info("watsonx client init failed — using local fallback.", exc_info=False)
        return None


# ---------------------------------------------------------------------------
# Brief generators
# ---------------------------------------------------------------------------

def _generate_brief_granite(
    plan: RebalancePlan,
    audit: PolicyAuditResult,
    gate: ConfidenceGateResult,
    client,
) -> str:
    """Call IBM Granite to produce a plain-language operational brief."""
    prompt = (
        "You are PulseShift Enterprise, an AI operational logistics assistant for a "
        "synthetic hospital network (zero real patient data). "
        "Write a concise, plain-language operational brief (3–5 sentences) for the "
        "hospital shift commander based on the following reallocation plan summary.\n\n"
        f"Plan ID: {plan.plan_id}\n"
        f"Solver mode: {plan.solver_mode}\n"
        f"Nurse assignments: {len(plan.assignments)} nurses dispatched\n"
        f"Equipment moves: {len(plan.equipment_moves)} item(s)\n"
        f"Baseline SOP violations (naive): {plan.baseline_violations}\n"
        f"Governed SOP violations (QUBO): {plan.governed_violations}\n"
        f"Policy status: {audit.policy_status.value}\n"
        f"Confidence score: {gate.confidence:.2f}\n"
        f"Execution status: {gate.status.value}\n"
        f"Policy violations: {[v.detail for v in audit.violations]}\n\n"
        "Operational Brief:"
    )
    try:
        response = client.generate_text(prompt=prompt, guardrails=False)
        return str(response).strip()
    except Exception:
        logger.info("Granite generate_text failed — falling back to local brief.", exc_info=False)
        raise


def _generate_brief_local(
    plan: RebalancePlan,
    audit: PolicyAuditResult,
    gate: ConfidenceGateResult,
) -> str:
    """Deterministic template brief — no external calls."""
    violation_summary = (
        f"{len(audit.violations)} violation(s): "
        + "; ".join(v.rule for v in audit.violations)
        if audit.violations
        else "No SOP violations."
    )
    action = (
        "Plan is APPROVED for execution."
        if gate.status.value == "APPROVED"
        else "Plan is PENDING HUMAN APPROVAL — supervisor sign-off required before execution."
    )
    return (
        f"[LOCAL FALLBACK BRIEF] PulseShift Operational Summary — Plan {plan.plan_id}. "
        f"Solver: {plan.solver_mode}. "
        f"{len(plan.assignments)} nurse(s) redeployed; "
        f"{len(plan.equipment_moves)} equipment move(s) initiated. "
        f"Governed QUBO violations: {plan.governed_violations} "
        f"(vs. naive baseline: {plan.baseline_violations}). "
        f"Policy audit: {audit.policy_status.value}. {violation_summary} "
        f"Confidence: {gate.confidence:.2f}. {action}"
    )


# ---------------------------------------------------------------------------
# ShiftCommander
# ---------------------------------------------------------------------------

class ShiftCommander:
    """
    Supervisor agent that orchestrates solve → audit → gate → brief.
    Logs every step to the audit DB.
    """

    def __init__(self, db_path=None) -> None:
        self._guard = PolicyGuard()
        self._db = AuditDB(db_path) if db_path else AuditDB()

    def run(
        self,
        event: HospitalEvent,
        solver_mode: str = "classical_exact",
    ) -> CommanderBrief:
        """
        Execute the full PulseShift pipeline for a given HospitalEvent.

        Returns a CommanderBrief with plan, audit, gate result, and
        a plain-language brief (Granite or local fallback).
        """
        run_id = uuid.uuid4().hex[:8].upper()

        # ------------------------------------------------------------------
        # Step 1 — Solve
        # ------------------------------------------------------------------
        t0 = time.perf_counter()
        plan: RebalancePlan = solver.solve(event, mode=solver_mode)
        solve_ms = (time.perf_counter() - t0) * 1000

        self._db.log(
            AuditDB.make_entry(
                agent="shift_commander:solve",
                latency_ms=round(solve_ms, 2),
                decision=f"plan_id={plan.plan_id}",
            )
        )
        logger.debug("Solve step: %.1f ms, plan=%s", solve_ms, plan.plan_id)

        # ------------------------------------------------------------------
        # Step 2 — Audit
        # ------------------------------------------------------------------
        t1 = time.perf_counter()
        audit: PolicyAuditResult = self._guard.audit(plan, event)
        audit_ms = (time.perf_counter() - t1) * 1000

        self._db.log(
            AuditDB.make_entry(
                agent="shift_commander:audit",
                latency_ms=round(audit_ms, 2),
                policy_status=audit.policy_status.value,
            )
        )
        logger.debug("Audit step: %.1f ms, status=%s", audit_ms, audit.policy_status.value)

        # ------------------------------------------------------------------
        # Step 3 — Confidence Gate
        # ------------------------------------------------------------------
        t2 = time.perf_counter()
        gate: ConfidenceGateResult = confidence_gate.evaluate(plan, audit)
        gate_ms = (time.perf_counter() - t2) * 1000

        self._db.log(
            AuditDB.make_entry(
                agent="shift_commander:gate",
                latency_ms=round(gate_ms, 2),
                confidence=gate.confidence,
                policy_status=gate.status.value,
            )
        )
        logger.debug(
            "Gate step: %.1f ms, confidence=%.3f, status=%s",
            gate_ms, gate.confidence, gate.status.value,
        )

        # ------------------------------------------------------------------
        # Step 4 — Brief generation
        # ------------------------------------------------------------------
        t3 = time.perf_counter()
        llm_source = LlmSource.LOCAL_FALLBACK
        brief_text: str

        client = _load_watsonx_client()
        if client is not None:
            try:
                brief_text = _generate_brief_granite(plan, audit, gate, client)
                llm_source = LlmSource.GRANITE_REMOTE
            except Exception:
                brief_text = _generate_brief_local(plan, audit, gate)
        else:
            brief_text = _generate_brief_local(plan, audit, gate)

        brief_ms = (time.perf_counter() - t3) * 1000
        self._db.log(
            AuditDB.make_entry(
                agent="shift_commander:brief",
                latency_ms=round(brief_ms, 2),
                decision=f"llm_source={llm_source.value}",
            )
        )
        logger.debug("Brief step: %.1f ms, source=%s", brief_ms, llm_source.value)

        return CommanderBrief(
            plan_id=plan.plan_id,
            brief_text=brief_text,
            rebalance_plan=plan,
            audit=audit,
            gate=gate,
            llm_source=llm_source,
        )
