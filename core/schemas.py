"""
core/schemas.py
All Pydantic v2 data contracts for PulseShift Enterprise.
No business logic, no secrets — pure data shapes.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class PolicyStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    INSUFFICIENT_POLICY_DATA = "INSUFFICIENT_POLICY_DATA"


class ConfidenceStatus(str, Enum):
    APPROVED = "APPROVED"
    PENDING_HUMAN_APPROVAL = "PENDING_HUMAN_APPROVAL"


class LlmSource(str, Enum):
    GRANITE_REMOTE = "granite_remote"
    LOCAL_FALLBACK = "local_fallback"


class ApprovalDecision(str, Enum):
    APPROVE = "approve"
    REJECT = "reject"


# ---------------------------------------------------------------------------
# Nested models
# ---------------------------------------------------------------------------


class NurseAssignment(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nurse_id: str
    from_unit: str
    to_unit: str
    shift_hours: float
    credential_match: bool


class EquipmentMove(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    item: str
    from_hospital: str
    to_hospital: str
    quantity: int


class PolicyViolation(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    rule: str
    detail: str
    severity: str


# ---------------------------------------------------------------------------
# Primary domain models
# ---------------------------------------------------------------------------


class HospitalEvent(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str
    event_type: str
    affected_unit: str
    beds_impacted: int
    nurses_unavailable: int
    equipment_items: list[str]
    timestamp: datetime


class RebalancePlan(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    plan_id: str
    assignments: list[NurseAssignment]
    equipment_moves: list[EquipmentMove]
    solver_mode: str
    qubo_objective: float
    baseline_violations: int
    governed_violations: int


class PolicyAuditResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    plan_id: str
    violations: list[PolicyViolation]
    policy_status: PolicyStatus
    audited_at: datetime


class ConfidenceGateResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    plan_id: str
    confidence: float
    status: ConfidenceStatus
    reasons: list[str]


class CommanderBrief(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    plan_id: str
    brief_text: str
    rebalance_plan: RebalancePlan
    audit: PolicyAuditResult
    gate: ConfidenceGateResult
    llm_source: LlmSource


# ---------------------------------------------------------------------------
# API request / response helpers
# ---------------------------------------------------------------------------


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    plan_id: str
    decision: ApprovalDecision
    supervisor_id: str


class OptimizeRequest(BaseModel):
    """Body for POST /optimize-rebalance."""

    model_config = ConfigDict(str_strip_whitespace=True)

    event: HospitalEvent
    solver_mode: str = "classical_exact"


class AuditPolicyRequest(BaseModel):
    """Body for POST /audit-policy."""

    model_config = ConfigDict(str_strip_whitespace=True)

    plan: RebalancePlan
    event: HospitalEvent


class AuditLogEntry(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    entry_id: str
    timestamp: datetime
    agent: str
    latency_ms: float
    confidence: Optional[float] = None
    policy_status: Optional[str] = None
    decision: Optional[str] = None
