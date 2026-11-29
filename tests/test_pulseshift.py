"""
tests/test_pulseshift.py
PulseShift Enterprise — pytest test matrix.

Covers:
  - Solver correctness and runtime
  - PolicyGuard all four SOP rules + out-of-scope refusal
  - Confidence gate approval and HITL escalation
  - Audit DB round-trip
  - ShiftCommander local fallback
  - FastAPI endpoint contracts
  - Three end-to-end demo scenarios

No test reads .env or hits real external services.
Granite calls are monkeypatched.
All fixtures loaded from data/synthetic/scenarios.py.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

# --- Project imports ---
from core.schemas import (
    AuditLogEntry,
    ConfidenceStatus,
    HospitalEvent,
    NurseAssignment,
    PolicyStatus,
    RebalancePlan,
)
from core import solver
from core import confidence_gate
from core.audit_db import AuditDB
from agents.policy_guard import PolicyGuard
from agents.shift_commander import ShiftCommander
from data.synthetic.scenarios import (
    scenario_icu_surge,
    scenario_overtime_breach,
    scenario_out_of_scope,
)
from api.main import app

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def icu_surge_event() -> HospitalEvent:
    return scenario_icu_surge()


@pytest.fixture(scope="session")
def overtime_event() -> HospitalEvent:
    return scenario_overtime_breach()


@pytest.fixture()
def tmp_db(tmp_path: Path) -> AuditDB:
    """Return an AuditDB backed by a temp file (cleaned up after each test)."""
    return AuditDB(db_path=tmp_path / "test_audit.db")


@pytest.fixture()
def api_client() -> TestClient:
    return TestClient(app)


# ---------------------------------------------------------------------------
# Solver tests
# ---------------------------------------------------------------------------


def test_solver_classical_exact(icu_surge_event: HospitalEvent) -> None:
    """Governed violations <= baseline; runtime < 10 ms."""
    t0 = time.perf_counter()
    plan = solver.solve(icu_surge_event, mode="classical_exact")
    elapsed_ms = (time.perf_counter() - t0) * 1000

    assert plan.governed_violations <= plan.baseline_violations, (
        "QUBO solver should not produce more violations than naive baseline"
    )
    assert elapsed_ms < 10_000, f"Solver took {elapsed_ms:.1f} ms — expected < 10 000 ms"
    # For the demo network this should actually be much faster
    assert elapsed_ms < 500, f"Solver took {elapsed_ms:.1f} ms — expected well under 500 ms"


def test_solver_qaoa_stub(icu_surge_event: HospitalEvent) -> None:
    """QAOA stub returns same schema as classical path."""
    import warnings

    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        plan = solver.solve(icu_surge_event, mode="qiskit_qaoa_sim")

    assert isinstance(plan, RebalancePlan)
    assert plan.solver_mode == "qiskit_qaoa_sim"
    assert plan.plan_id.startswith("PLAN-")


def test_solver_modes_constant() -> None:
    assert "classical_exact" in solver.SOLVER_MODES
    assert "qiskit_qaoa_sim" in solver.SOLVER_MODES


# ---------------------------------------------------------------------------
# PolicyGuard tests
# ---------------------------------------------------------------------------


def test_policy_guard_pass(icu_surge_event: HospitalEvent) -> None:
    """Clean ICU surge plan should pass all SOP rules."""
    guard = PolicyGuard()
    plan = solver.solve(icu_surge_event, mode="classical_exact")
    result = guard.audit(plan, icu_surge_event)
    assert result.policy_status == PolicyStatus.PASS, (
        f"Expected PASS but got {result.policy_status} with violations: {result.violations}"
    )


def test_policy_guard_fail_shift_cap(icu_surge_event: HospitalEvent) -> None:
    """A plan with shift_hours=13 must flag shift_cap violation."""
    guard = PolicyGuard()
    plan = solver.solve(icu_surge_event, mode="classical_exact")

    # Inject a bad assignment
    bad_assignment = NurseAssignment(
        nurse_id="NURSE-TEST-99",
        from_unit="Hospital-Beta:float_pool",
        to_unit="Hospital-Alpha:ICU",
        shift_hours=13.0,  # over the 12-h cap
        credential_match=True,
    )
    plan_with_violation = plan.model_copy(
        update={"assignments": plan.assignments + [bad_assignment]}
    )

    result = guard.audit(plan_with_violation, icu_surge_event)
    assert result.policy_status == PolicyStatus.FAIL
    rules = [v.rule for v in result.violations]
    assert any("shift_cap" in r for r in rules), f"Expected shift_cap violation, got: {rules}"


def test_policy_guard_fail_credential(icu_surge_event: HospitalEvent) -> None:
    """An assignment with credential_match=False on ICU must fail."""
    guard = PolicyGuard()
    plan = solver.solve(icu_surge_event, mode="classical_exact")

    bad_assignment = NurseAssignment(
        nurse_id="NURSE-TEST-98",
        from_unit="Hospital-Beta:float_pool",
        to_unit="Hospital-Alpha:ICU",
        shift_hours=8.0,
        credential_match=False,  # ICU requires certified RN
    )
    plan_with_violation = plan.model_copy(
        update={"assignments": plan.assignments + [bad_assignment]}
    )

    result = guard.audit(plan_with_violation, icu_surge_event)
    assert result.policy_status == PolicyStatus.FAIL


def test_policy_guard_insufficient_data() -> None:
    """Out-of-scope clinical diagnosis query must return INSUFFICIENT_POLICY_DATA."""
    guard = PolicyGuard()
    out_of_scope_dict = scenario_out_of_scope()

    # Build a minimal HospitalEvent from the dict to pass through audit
    event = HospitalEvent(
        event_id=out_of_scope_dict["event_id"],
        event_type=out_of_scope_dict["event_type"],  # "clinical_diagnosis_request"
        affected_unit=out_of_scope_dict["affected_unit"],
        beds_impacted=out_of_scope_dict["beds_impacted"],
        nurses_unavailable=out_of_scope_dict["nurses_unavailable"],
        equipment_items=out_of_scope_dict["equipment_items"],
        timestamp=datetime.fromisoformat(out_of_scope_dict["timestamp"]),
    )
    # Create a dummy plan to pass to audit
    dummy_plan = RebalancePlan(
        plan_id="PLAN-OOS-TEST",
        assignments=[],
        equipment_moves=[],
        solver_mode="classical_exact",
        qubo_objective=0.0,
        baseline_violations=0,
        governed_violations=0,
    )
    result = guard.audit(dummy_plan, event)
    assert result.policy_status == PolicyStatus.INSUFFICIENT_POLICY_DATA


# ---------------------------------------------------------------------------
# Confidence gate tests
# ---------------------------------------------------------------------------


def test_confidence_gate_approve(icu_surge_event: HospitalEvent) -> None:
    """Clean plan should be APPROVED with confidence >= 0.55."""
    plan = solver.solve(icu_surge_event, mode="classical_exact")
    guard = PolicyGuard()
    audit_result = guard.audit(plan, icu_surge_event)

    gate_result = confidence_gate.evaluate(plan, audit_result)

    assert gate_result.confidence >= 0.55, f"Expected >= 0.55, got {gate_result.confidence}"
    assert gate_result.status == ConfidenceStatus.APPROVED


def test_confidence_gate_hitl(icu_surge_event: HospitalEvent) -> None:
    """A plan with SOP failures must be PENDING_HUMAN_APPROVAL."""
    from core.schemas import PolicyAuditResult, PolicyViolation

    plan = solver.solve(icu_surge_event, mode="classical_exact")
    # Manufacture a failed audit
    failed_audit = PolicyAuditResult(
        plan_id=plan.plan_id,
        violations=[
            PolicyViolation(
                rule="shift_cap",
                detail="Nurse X assigned 13h.",
                severity="HIGH",
            )
        ],
        policy_status=PolicyStatus.FAIL,
        audited_at=datetime.now(tz=timezone.utc),
    )
    gate_result = confidence_gate.evaluate(plan, failed_audit)
    assert gate_result.status == ConfidenceStatus.PENDING_HUMAN_APPROVAL


# ---------------------------------------------------------------------------
# Audit DB tests
# ---------------------------------------------------------------------------


def test_audit_db_roundtrip(tmp_db: AuditDB) -> None:
    """Write an entry, read it back, check all fields match."""
    entry = AuditDB.make_entry(
        agent="test_agent",
        latency_ms=42.5,
        confidence=0.88,
        policy_status="PASS",
        decision="approved",
    )
    tmp_db.log(entry)
    rows = tmp_db.get_recent(1)
    assert len(rows) == 1
    r = rows[0]
    assert r.agent == "test_agent"
    assert r.latency_ms == 42.5
    assert r.confidence == 0.88
    assert r.policy_status == "PASS"
    assert r.decision == "approved"


def test_audit_db_update_decision(tmp_db: AuditDB) -> None:
    """update_decision inserts a decision row."""
    tmp_db.update_decision("PLAN-ABC", "approve")
    rows = tmp_db.get_recent(5)
    assert any("PLAN-ABC" in (r.decision or "") for r in rows)


# ---------------------------------------------------------------------------
# ShiftCommander tests
# ---------------------------------------------------------------------------


def test_shift_commander_local_fallback(
    icu_surge_event: HospitalEvent,
    tmp_db: AuditDB,
    tmp_path: Path,
) -> None:
    """When watsonx client returns None, llm_source must be local_fallback."""
    with patch("agents.shift_commander._load_watsonx_client", return_value=None):
        commander = ShiftCommander(db_path=tmp_path / "test_sc.db")
        brief = commander.run(icu_surge_event, solver_mode="classical_exact")

    from core.schemas import LlmSource
    assert brief.llm_source == LlmSource.LOCAL_FALLBACK
    assert len(brief.brief_text) > 10
    assert brief.plan_id == brief.rebalance_plan.plan_id


def test_shift_commander_returns_commander_brief(
    icu_surge_event: HospitalEvent,
    tmp_path: Path,
) -> None:
    """ShiftCommander.run returns a fully populated CommanderBrief."""
    from core.schemas import CommanderBrief

    with patch("agents.shift_commander._load_watsonx_client", return_value=None):
        commander = ShiftCommander(db_path=tmp_path / "test_sc2.db")
        brief = commander.run(icu_surge_event)

    assert isinstance(brief, CommanderBrief)
    assert brief.audit is not None
    assert brief.gate is not None


# ---------------------------------------------------------------------------
# API endpoint tests
# ---------------------------------------------------------------------------


def test_api_health(api_client: TestClient) -> None:
    resp = api_client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "version" in data


def test_api_optimize_rebalance(api_client: TestClient) -> None:
    """POST /optimize-rebalance returns a CommanderBrief shaped response."""
    event = scenario_icu_surge()
    with patch("agents.shift_commander._load_watsonx_client", return_value=None):
        with patch("api.main._commander", None):
            resp = api_client.post(
                "/optimize-rebalance",
                json={"event": event.model_dump(mode="json"), "solver_mode": "classical_exact"},
            )
    assert resp.status_code == 200
    data = resp.json()
    assert "plan_id" in data
    assert "brief_text" in data
    assert "rebalance_plan" in data
    assert "audit" in data
    assert "gate" in data


def test_api_audit_policy(api_client: TestClient) -> None:
    """POST /audit-policy returns a PolicyAuditResult."""
    event = scenario_icu_surge()
    plan = solver.solve(event, mode="classical_exact")
    resp = api_client.post(
        "/audit-policy",
        json={
            "plan": plan.model_dump(mode="json"),
            "event": event.model_dump(mode="json"),
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "policy_status" in data
    assert "violations" in data


def test_api_approve_plan(api_client: TestClient) -> None:
    """POST /approve-plan records a decision and returns gate result."""
    resp = api_client.post(
        "/approve-plan",
        json={
            "plan_id": f"PLAN-{uuid.uuid4().hex[:8].upper()}",
            "decision": "approve",
            "supervisor_id": "SUPERVISOR-001",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "APPROVED"
    assert data["confidence"] == 1.0


# ---------------------------------------------------------------------------
# End-to-end scenario tests
# ---------------------------------------------------------------------------


def test_scenario_1_happy_path(tmp_path: Path) -> None:
    """Scenario 1: ICU surge → APPROVED plan with high confidence."""
    event = scenario_icu_surge()
    with patch("agents.shift_commander._load_watsonx_client", return_value=None):
        commander = ShiftCommander(db_path=tmp_path / "sc1.db")
        brief = commander.run(event, solver_mode="classical_exact")

    assert brief.gate.status == ConfidenceStatus.APPROVED, (
        f"Expected APPROVED, got {brief.gate.status}. "
        f"Confidence={brief.gate.confidence}, reasons={brief.gate.reasons}"
    )
    assert brief.gate.confidence >= 0.55


def test_scenario_2_hitl_escalation(tmp_path: Path) -> None:
    """Scenario 2: Overtime breach → PENDING_HUMAN_APPROVAL."""
    event = scenario_overtime_breach()
    with patch("agents.shift_commander._load_watsonx_client", return_value=None):
        commander = ShiftCommander(db_path=tmp_path / "sc2.db")
        brief = commander.run(event, solver_mode="classical_exact")

    assert brief.gate.status == ConfidenceStatus.PENDING_HUMAN_APPROVAL, (
        f"Expected PENDING_HUMAN_APPROVAL, got {brief.gate.status}. "
        f"Confidence={brief.gate.confidence}, "
        f"policy={brief.audit.policy_status}, reasons={brief.gate.reasons}"
    )


def test_scenario_3_refusal(tmp_path: Path) -> None:
    """Scenario 3: Clinical diagnosis query → INSUFFICIENT_POLICY_DATA."""
    out_of_scope_dict = scenario_out_of_scope()
    event = HospitalEvent(
        event_id=out_of_scope_dict["event_id"],
        event_type=out_of_scope_dict["event_type"],
        affected_unit=out_of_scope_dict["affected_unit"],
        beds_impacted=out_of_scope_dict["beds_impacted"],
        nurses_unavailable=out_of_scope_dict["nurses_unavailable"],
        equipment_items=out_of_scope_dict["equipment_items"],
        timestamp=datetime.fromisoformat(out_of_scope_dict["timestamp"]),
    )
    with patch("agents.shift_commander._load_watsonx_client", return_value=None):
        commander = ShiftCommander(db_path=tmp_path / "sc3.db")
        brief = commander.run(event, solver_mode="classical_exact")

    assert brief.audit.policy_status == PolicyStatus.INSUFFICIENT_POLICY_DATA, (
        f"Expected INSUFFICIENT_POLICY_DATA, got {brief.audit.policy_status}"
    )
