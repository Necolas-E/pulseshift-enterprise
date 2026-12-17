from __future__ import annotations

from policyguard_edge.audit_ledger import HashChainedAuditLedger
from policyguard_edge.gates import (
    ThermodynamicLimits,
    evaluate_confidence_gate,
    evaluate_thermodynamic_veto,
)
from policyguard_edge.schemas import GovernanceVerdict, PolicyEvaluationRequest


class PolicyGuard:
    """
    Deterministic governance engine enforcing:
      1. Axiomatic Subordination (scope & citation locks -> INSUFFICIENT_POLICY_DATA)
      2. Thermodynamic & Compute Veto (hardware/PCM/token/QPU caps)
      3. Hard SOP rule enforcement & IEEE-754-safe Confidence Gate
      4. Degraded Tier-0 Fail-Safe Mode when operator is unreachable
    """

    def __init__(
        self,
        limits: ThermodynamicLimits | None = None,
        hitl_floor: float = 0.55,
        auto_approve_threshold: float = 0.85,
        ledger: HashChainedAuditLedger | None = None,
    ) -> None:
        self.limits = limits or ThermodynamicLimits()
        self.hitl_floor = hitl_floor
        self.auto_approve_threshold = auto_approve_threshold
        self.ledger = ledger

    def _emit(self, verdict: GovernanceVerdict) -> GovernanceVerdict:
        if self.ledger is not None:
            self.ledger.record(verdict)
        return verdict

    def evaluate(self, request: PolicyEvaluationRequest) -> GovernanceVerdict:
        # 1. Scope & citation grounding check (Axiomatic Subordination)
        unknown_policies = sorted(
            set(request.cited_policy_ids) - set(request.known_policy_ids)
        )
        if not request.in_scope or not request.cited_policy_ids or unknown_policies:
            reasons: list[str] = []
            if not request.in_scope:
                reasons.append("REQUEST_OUT_OF_DOMAIN_SCOPE")
            if not request.cited_policy_ids:
                reasons.append("NO_POLICY_CITATIONS_PROVIDED")
            if unknown_policies:
                reasons.append(f"UNVERIFIED_POLICY_CITATIONS: {unknown_policies}")
            return self._emit(
                GovernanceVerdict(
                    request_id=request.request_id,
                    decision="INSUFFICIENT_POLICY_DATA",
                    approved=False,
                    requires_hitl=True,
                    tier0_failsafe_active=False,
                    reasons=reasons,
                    brief=request.brief,
                )
            )

        # 2. Thermodynamic & compute veto check
        vetoed, thermo_reasons = evaluate_thermodynamic_veto(
            request.telemetry, self.limits
        )
        if vetoed:
            if not request.operator_reachable:
                return self._emit(
                    GovernanceVerdict(
                        request_id=request.request_id,
                        decision="TIER0_FAILSAFE",
                        approved=False,
                        requires_hitl=True,
                        tier0_failsafe_active=True,
                        reasons=thermo_reasons + ["OPERATOR_UNREACHABLE_SHED_INFERENCE"],
                        brief=request.brief,
                    )
                )
            return self._emit(
                GovernanceVerdict(
                    request_id=request.request_id,
                    decision="THERMODYNAMIC_VETO",
                    approved=False,
                    requires_hitl=True,
                    tier0_failsafe_active=False,
                    reasons=thermo_reasons,
                    brief=request.brief,
                )
            )

        # 3. Hard SOP violations & IEEE-754-safe confidence gate
        conf_ok, conf_reason = evaluate_confidence_gate(
            request.confidence,
            hitl_floor=self.hitl_floor,
            auto_approve_threshold=self.auto_approve_threshold,
        )
        blocking_reasons = list(request.hard_rule_violations)
        if not conf_ok:
            blocking_reasons.append(conf_reason)

        if blocking_reasons:
            if not request.operator_reachable:
                return self._emit(
                    GovernanceVerdict(
                        request_id=request.request_id,
                        decision="TIER0_FAILSAFE",
                        approved=False,
                        requires_hitl=True,
                        tier0_failsafe_active=True,
                        reasons=blocking_reasons + ["OPERATOR_UNREACHABLE_SHED_INFERENCE"],
                        brief=request.brief,
                    )
                )
            return self._emit(
                GovernanceVerdict(
                    request_id=request.request_id,
                    decision="PENDING_HUMAN_APPROVAL",
                    approved=False,
                    requires_hitl=True,
                    tier0_failsafe_active=False,
                    reasons=blocking_reasons,
                    brief=request.brief,
                )
            )

        # 4. All deterministic gates satisfied
        return self._emit(
            GovernanceVerdict(
                request_id=request.request_id,
                decision="APPROVED",
                approved=True,
                requires_hitl=False,
                tier0_failsafe_active=False,
                reasons=["ALL_POLICY_THERMAL_AND_CONFIDENCE_GATES_PASSED"],
                brief=request.brief,
            )
        )
