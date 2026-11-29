"""
core/confidence_gate.py
Governance gate for PulseShift Enterprise.

Computes a numeric confidence score (0.0–1.0) from solver output and policy
audit results, then sets plan execution status:
  - APPROVED             : confidence >= 0.55 AND policy_status == PASS
  - PENDING_HUMAN_APPROVAL: confidence < 0.55 OR any policy violation

No secrets referenced or logged.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from core.schemas import (
    ConfidenceGateResult,
    ConfidenceStatus,
    PolicyAuditResult,
    PolicyStatus,
    RebalancePlan,
)

logger = logging.getLogger(__name__)

_CONFIG_PATH = Path(__file__).parent.parent / "configs" / "pulseshift_hospital.json"


def _load_threshold(path: Path = _CONFIG_PATH) -> float:
    with open(path) as fh:
        cfg = json.load(fh)
    return float(cfg["sop_thresholds"]["confidence_hitl_threshold"])


_HITL_THRESHOLD: float = _load_threshold()

# Penalty weights (tunable — documented here for transparency)
_PER_VIOLATION_PENALTY = 0.15     # deducted per SOP violation
_OBJECTIVE_SCALE = 0.0005         # scales raw QUBO objective into [0, ~0.1]
_MAX_OBJECTIVE_PENALTY = 0.10     # cap so a large objective doesn't dominate


def evaluate(
    plan: RebalancePlan,
    audit_result: PolicyAuditResult,
    hitl_threshold: float | None = None,
) -> ConfidenceGateResult:
    """
    Evaluate a plan and its audit result, returning a ConfidenceGateResult.

    Scoring formula
    ---------------
    score = 1.0
          - (num_violations × PER_VIOLATION_PENALTY)
          - min(qubo_objective × OBJECTIVE_SCALE, MAX_OBJECTIVE_PENALTY)

    score is clamped to [0.0, 1.0].

    Status
    ------
    APPROVED             if score >= threshold AND policy_status == PASS
    PENDING_HUMAN_APPROVAL otherwise
    """
    threshold = hitl_threshold if hitl_threshold is not None else _HITL_THRESHOLD
    reasons: list[str] = []

    # --- Violation penalty ---
    num_violations = len(audit_result.violations)
    violation_penalty = num_violations * _PER_VIOLATION_PENALTY
    if num_violations > 0:
        reasons.append(f"{num_violations} SOP violation(s) detected.")

    # --- QUBO objective penalty ---
    obj_penalty = min(plan.qubo_objective * _OBJECTIVE_SCALE, _MAX_OBJECTIVE_PENALTY)
    if obj_penalty > 0.01:
        reasons.append(f"QUBO objective {plan.qubo_objective:.2f} contributes {obj_penalty:.3f} penalty.")

    # --- Governed vs. baseline improvement bonus (up to +0.05) ---
    improvement_bonus = 0.0
    if plan.baseline_violations > 0:
        improvement_ratio = 1.0 - (plan.governed_violations / plan.baseline_violations)
        improvement_bonus = min(improvement_ratio * 0.05, 0.05)

    # --- INSUFFICIENT_POLICY_DATA ⇒ cannot approve ---
    if audit_result.policy_status == PolicyStatus.INSUFFICIENT_POLICY_DATA:
        reasons.append("Policy data insufficient; out-of-scope query.")
        return ConfidenceGateResult(
            plan_id=plan.plan_id,
            confidence=0.0,
            status=ConfidenceStatus.PENDING_HUMAN_APPROVAL,
            reasons=reasons,
        )

    # --- Compute final score ---
    score = 1.0 - violation_penalty - obj_penalty + improvement_bonus
    score = max(0.0, min(1.0, score))

    # --- Determine status ---
    policy_ok = audit_result.policy_status == PolicyStatus.PASS
    if score >= threshold and policy_ok:
        status = ConfidenceStatus.APPROVED
    else:
        status = ConfidenceStatus.PENDING_HUMAN_APPROVAL
        if score < threshold:
            reasons.append(f"Confidence {score:.3f} below HITL threshold {threshold}.")
        if not policy_ok:
            reasons.append(f"Policy status is {audit_result.policy_status.value}.")

    return ConfidenceGateResult(
        plan_id=plan.plan_id,
        confidence=round(score, 4),
        status=status,
        reasons=reasons,
    )
