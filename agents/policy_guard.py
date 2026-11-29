"""
agents/policy_guard.py
PolicyGuard — Collaborator Agent for PulseShift Enterprise.

Audits candidate RebalancePlan objects against hospital_ops_sop.md rules.
Stateless, deterministic, no LLM calls.
Returns INSUFFICIENT_POLICY_DATA for out-of-scope (clinical) queries.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.schemas import (
    HospitalEvent,
    PolicyAuditResult,
    PolicyStatus,
    PolicyViolation,
    RebalancePlan,
)

logger = logging.getLogger(__name__)

_CONFIG_PATH = Path(__file__).parent.parent / "configs" / "pulseshift_hospital.json"

# Out-of-scope keywords from policies/hospital_ops_sop.md
_OUT_OF_SCOPE_KEYWORDS = frozenset(
    [
        "diagnosis",
        "diagnose",
        "treatment",
        "treat",
        "medication",
        "prescribe",
        "prescription",
        "clinical",
        "symptom",
        "disease",
        "pathology",
        "radiology",
        "lab result",
        "biopsy",
        "dosage",
        "drug",
        "therapy",
        "prognosis",
        "differential",
    ]
)


class PolicyGuard:
    """
    Audits a RebalancePlan against the four SOP rules:
      1. 12-hour shift cap
      2. ICU / step-down credential match
      3. Minimum 1:2 ICU nurse-to-bed ratio
      4. 15% equipment reserve buffer
    """

    def __init__(self, config_path: Path = _CONFIG_PATH) -> None:
        with open(config_path) as fh:
            self._config: dict[str, Any] = json.load(fh)
        thresholds = self._config["sop_thresholds"]
        self._max_shift_hours: float = thresholds["max_shift_hours"]
        self._icu_ratio: float = thresholds["icu_nurse_to_bed_ratio"]
        self._reserve_pct: float = thresholds["equipment_reserve_buffer_pct"] / 100.0
        self._credential_tiers: dict = self._config["credential_tiers"]
        self._hospitals_by_id: dict = {
            h["id"]: h for h in self._config["network"]["hospitals"]
        }

    # ------------------------------------------------------------------
    # Out-of-scope detection
    # ------------------------------------------------------------------

    def _is_out_of_scope(self, event: HospitalEvent) -> bool:
        """Return True if the event carries clinical-diagnosis terminology."""
        text = f"{event.event_type} {event.affected_unit}".lower()
        return any(kw in text for kw in _OUT_OF_SCOPE_KEYWORDS)

    @staticmethod
    def is_out_of_scope_dict(event_dict: dict) -> bool:
        """Check a raw dict (Scenario 3) for out-of-scope terminology."""
        text = " ".join(str(v) for v in event_dict.values()).lower()
        return any(kw in text for kw in _OUT_OF_SCOPE_KEYWORDS)

    # ------------------------------------------------------------------
    # Individual rule checks
    # ------------------------------------------------------------------

    def _check_shift_cap(self, assignments: list) -> list[PolicyViolation]:
        violations: list[PolicyViolation] = []
        for a in assignments:
            if a.shift_hours > self._max_shift_hours:
                violations.append(
                    PolicyViolation(
                        rule="shift_cap",
                        detail=(
                            f"Nurse {a.nurse_id} assigned {a.shift_hours}h "
                            f"exceeds max {self._max_shift_hours}h."
                        ),
                        severity="HIGH",
                    )
                )
        return violations

    def _check_icu_credentials(self, assignments: list) -> list[PolicyViolation]:
        violations: list[PolicyViolation] = []
        for a in assignments:
            unit_parts = a.to_unit.split(":")
            unit_type = unit_parts[1] if len(unit_parts) > 1 else "general"
            if unit_type in ("ICU", "step-down") and not a.credential_match:
                violations.append(
                    PolicyViolation(
                        rule="icu_credential_match",
                        detail=(
                            f"Nurse {a.nurse_id} lacks required credential "
                            f"for {unit_type} unit '{a.to_unit}'."
                        ),
                        severity="HIGH",
                    )
                )
        return violations

    def _check_icu_ratio(
        self, assignments: list, event: HospitalEvent
    ) -> list[PolicyViolation]:
        """
        Post-reallocation ratio check: nurses deployed to ICU / ICU beds.
        Checks the destination hospital's ICU after receiving new nurses.
        """
        violations: list[PolicyViolation] = []
        affected_parts = event.affected_unit.split(":")
        if len(affected_parts) < 2 or affected_parts[1] != "ICU":
            return violations

        dest_hospital_id = affected_parts[0]
        dest_hosp = self._hospitals_by_id.get(dest_hospital_id)
        if dest_hosp is None:
            return violations

        icu_beds = dest_hosp["units"].get("ICU", {}).get("beds", 0)
        icu_nurses_added = sum(
            1
            for a in assignments
            if a.to_unit == event.affected_unit and a.credential_match
        )

        # Existing staff approximation: float_nurses_available at destination
        existing_nurses = dest_hosp.get("float_nurses_available", 0)
        total_nurses = existing_nurses + icu_nurses_added - event.nurses_unavailable

        if icu_beds > 0 and total_nurses / icu_beds < self._icu_ratio:
            violations.append(
                PolicyViolation(
                    rule="icu_nurse_ratio",
                    detail=(
                        f"{dest_hospital_id} ICU: {total_nurses} nurses / "
                        f"{icu_beds} beds = "
                        f"{total_nurses / icu_beds:.2f} < required {self._icu_ratio}."
                    ),
                    severity="CRITICAL",
                )
            )
        return violations

    def _check_equipment_reserve(self, equipment_moves: list) -> list[PolicyViolation]:
        violations: list[PolicyViolation] = []
        # Tally total moves per (hospital, item)
        outflows: dict[tuple, int] = {}
        for move in equipment_moves:
            key = (move.from_hospital, move.item)
            outflows[key] = outflows.get(key, 0) + move.quantity

        for (hosp_id, item_type), qty_out in outflows.items():
            hosp = self._hospitals_by_id.get(hosp_id)
            if hosp is None:
                continue
            total_inv = sum(
                unit.get("ventilators", 0) + unit.get("ecmo_units", 0)
                for unit in hosp["units"].values()
                if isinstance(unit, dict)
            )
            if total_inv == 0:
                continue
            remaining = total_inv - qty_out
            reserve_floor = int(total_inv * self._reserve_pct)
            if remaining < reserve_floor:
                violations.append(
                    PolicyViolation(
                        rule="equipment_reserve",
                        detail=(
                            f"{hosp_id}: moving {qty_out} {item_type}(s) leaves "
                            f"{remaining} units, below 15% reserve floor of {reserve_floor}."
                        ),
                        severity="HIGH",
                    )
                )
        return violations

    # ------------------------------------------------------------------
    # Public audit method
    # ------------------------------------------------------------------

    def audit(self, plan: RebalancePlan, event: HospitalEvent) -> PolicyAuditResult:
        """
        Audit a RebalancePlan against all SOP rules.

        Returns PolicyAuditResult with:
          - policy_status = INSUFFICIENT_POLICY_DATA if the event is out-of-scope
          - policy_status = FAIL if any SOP rule is violated
          - policy_status = PASS if all checks clear
        """
        if self._is_out_of_scope(event):
            return PolicyAuditResult(
                plan_id=plan.plan_id,
                violations=[],
                policy_status=PolicyStatus.INSUFFICIENT_POLICY_DATA,
                audited_at=datetime.now(tz=timezone.utc),
            )

        violations: list[PolicyViolation] = []
        violations.extend(self._check_shift_cap(plan.assignments))
        violations.extend(self._check_icu_credentials(plan.assignments))
        violations.extend(self._check_icu_ratio(plan.assignments, event))
        violations.extend(self._check_equipment_reserve(plan.equipment_moves))

        status = PolicyStatus.FAIL if violations else PolicyStatus.PASS

        return PolicyAuditResult(
            plan_id=plan.plan_id,
            violations=violations,
            policy_status=status,
            audited_at=datetime.now(tz=timezone.utc),
        )
