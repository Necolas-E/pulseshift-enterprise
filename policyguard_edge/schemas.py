from __future__ import annotations

import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

GovernanceDecision = Literal[
    "APPROVED",
    "PENDING_HUMAN_APPROVAL",
    "INSUFFICIENT_POLICY_DATA",
    "THERMODYNAMIC_VETO",
    "TIER0_FAILSAFE",
]

_WORD_RE = re.compile(r"[A-Za-z0-9'-]+")
_BANNED_JARGON = frozenset(
    {
        "qubit",
        "qubits",
        "cryogenic",
        "decoherence",
        "qubo",
        "qaoa",
        "qldpc",
        "majorana",
        "hamiltonian",
        "eigenvalue",
        "axiomatic",
        "stochastic",
        "thermodynamic",
        "enthalpy",
        "epistemic",
        "squid",
        "squids",
        "qkd",
        "qec",
    }
)
_VALID_BANDWIDTH_CAPS = frozenset({3, 5, 7})


class DualRegisterNode(BaseModel):
    """Single Dual-Register translation node pairing plain-language bridge and URI anchor."""

    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(..., min_length=1)
    listener_bridge: str = Field(..., min_length=1)
    precision_anchor_uri: str = Field(
        ..., pattern=r"^urn:[a-z0-9][a-z0-9-]{0,31}:.+$"
    )
    applied_domain: str = Field(..., min_length=1)
    pause_ms: int = Field(default=1000, ge=600, le=2500)

    @field_validator("listener_bridge")
    @classmethod
    def validate_listener_bridge(cls, value: str) -> str:
        tokens = _WORD_RE.findall(value)
        if not (1 <= len(tokens) <= 6):
            raise ValueError(
                f"listener_bridge must contain 1 to 6 words (got {len(tokens)})."
            )
        jargon_hits = sorted({t.lower() for t in tokens} & _BANNED_JARGON)
        if jargon_hits:
            raise ValueError(
                f"listener_bridge contains disallowed jargon: {jargon_hits}"
            )
        return value.strip()


class DualRegisterBrief(BaseModel):
    """Bandwidth-governed Dual-Register node bundle capped strictly at B in {3, 5, 7}."""

    model_config = ConfigDict(extra="forbid")

    nodes: list[DualRegisterNode]

    @field_validator("nodes")
    @classmethod
    def validate_node_bandwidth_cap(
        cls, value: list[DualRegisterNode]
    ) -> list[DualRegisterNode]:
        if len(value) not in _VALID_BANDWIDTH_CAPS:
            raise ValueError(
                f"DualRegisterBrief node count must be in {{3, 5, 7}} (got {len(value)})."
            )
        return value


class ThermodynamicTelemetry(BaseModel):
    """Physical enclosure, PCM reset, QPU reserve, and compute-budget telemetry."""

    model_config = ConfigDict(extra="forbid")

    junction_temp_c: float
    ambient_temp_c: float
    power_draw_w: float = Field(..., ge=0.0)
    pcm_melt_fraction: float = Field(..., ge=0.0, le=1.0)
    hours_below_pcm_freeze_last_24h: float = Field(..., ge=0.0, le=24.0)
    qpu_minutes_remaining: float | None = Field(default=None, ge=0.0)
    reasoning_tokens_used: int = Field(default=0, ge=0)
    turn_count: int = Field(default=1, ge=1)


class PolicyEvaluationRequest(BaseModel):
    """Strict input contract for PolicyGuard evaluation."""

    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(..., min_length=1)
    in_scope: bool
    cited_policy_ids: list[str] = Field(default_factory=list)
    known_policy_ids: list[str] = Field(default_factory=list)
    hard_rule_violations: list[str] = Field(default_factory=list)
    confidence: float
    operator_reachable: bool = True
    telemetry: ThermodynamicTelemetry
    brief: DualRegisterBrief | None = None


class GovernanceVerdict(BaseModel):
    """Deterministic PolicyGuard decision envelope."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    decision: GovernanceDecision
    approved: bool
    requires_hitl: bool
    tier0_failsafe_active: bool
    reasons: list[str]
    brief: DualRegisterBrief | None = None
