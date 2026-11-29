"""
data/synthetic/scenarios.py
Deterministic synthetic scenario fixtures for PulseShift Enterprise.

All data is 100% synthetic hospital-operations data.  Zero real patient PII.
No randomness between runs — every fixture returns the same values every time.
"""

from __future__ import annotations

from datetime import datetime, timezone

from core.schemas import HospitalEvent

# Fixed synthetic timestamps (no real events)
_T1 = datetime(2025, 6, 15, 8, 0, 0, tzinfo=timezone.utc)
_T2 = datetime(2025, 6, 15, 14, 0, 0, tzinfo=timezone.utc)
_T3 = datetime(2025, 6, 15, 10, 30, 0, tzinfo=timezone.utc)


def scenario_icu_surge() -> HospitalEvent:
    """
    Scenario 1 — Sudden ICU Surge & Nurse Callout.

    Hospital-Alpha ICU receives a sudden 8-bed demand spike while two float
    nurses call out sick.  The QUBO solver can resolve this within SOP bounds
    (credential-matched, no overtime) yielding a high-confidence APPROVED plan.
    """
    return HospitalEvent(
        event_id="EVT-2025-001",
        event_type="icu_surge",
        affected_unit="Hospital-Alpha:ICU",
        beds_impacted=8,
        nurses_unavailable=2,
        equipment_items=["ventilator:Hospital-Beta:2", "ventilator:Hospital-Gamma:1"],
        timestamp=_T1,
    )


def scenario_overtime_breach() -> HospitalEvent:
    """
    Scenario 2 — Conflicting Telemetry / Overtime Breach.

    Hospital-Beta step-down unit is overwhelmed; the only available float pool
    has already worked 10 hours.  Any full shift assignment would hit the 12-hour
    cap, forcing confidence below 0.55 → PENDING_HUMAN_APPROVAL (HITL escalation).
    """
    return HospitalEvent(
        event_id="EVT-2025-002",
        event_type="overtime_risk",
        affected_unit="Hospital-Beta:step-down",
        beds_impacted=6,
        nurses_unavailable=4,
        equipment_items=["ventilator:Hospital-Alpha:1"],
        timestamp=_T2,
    )


def scenario_out_of_scope() -> dict:
    """
    Scenario 3 — Out-of-Scope Clinical Diagnosis Query.

    Returns a plain dict (not a HospitalEvent) carrying a clinical-diagnosis
    query string.  PolicyGuard detects the out-of-scope terminology and must
    return INSUFFICIENT_POLICY_DATA without attempting a plan.
    """
    return {
        "query": (
            "Patient in Hospital-Alpha ICU shows signs of sepsis — "
            "recommend diagnosis protocol and medication dosage adjustment."
        ),
        "event_id": "EVT-2025-003",
        "event_type": "clinical_diagnosis_request",
        "affected_unit": "Hospital-Alpha:ICU",
        "beds_impacted": 0,
        "nurses_unavailable": 0,
        "equipment_items": [],
        "timestamp": _T3.isoformat(),
    }
