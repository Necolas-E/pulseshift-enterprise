import sqlite3
import pytest
from pydantic import ValidationError

from policyguard_edge.audit_ledger import HashChainedAuditLedger
from policyguard_edge.gates import evaluate_confidence_gate
from policyguard_edge.guard import PolicyGuard
from policyguard_edge.schemas import (
    DualRegisterBrief,
    DualRegisterNode,
    PolicyEvaluationRequest,
    ThermodynamicTelemetry,
)


def _valid_brief() -> DualRegisterBrief:
    return DualRegisterBrief(
        nodes=[
            DualRegisterNode(
                node_id="Trunk-0",
                listener_bridge="Strict shells protect fragile computing states.",
                precision_anchor_uri="urn:glassbox:arch:multi_scale_isolation:v2.0",
                applied_domain="Core Mandate",
                pause_ms=1200,
            ),
            DualRegisterNode(
                node_id="Branch-1",
                listener_bridge="Error codes protect fragile quantum states.",
                precision_anchor_uri="urn:glassbox:qec:surface_qldpc_codes:v2.0",
                applied_domain="Fault-Tolerant Qubits",
                pause_ms=1500,
            ),
            DualRegisterNode(
                node_id="Branch-2",
                listener_bridge="Sealed metal boxes replace fragile fans.",
                precision_anchor_uri="urn:glassbox:edge:ip67_pcm_enclosure:v2.0",
                applied_domain="Tier 1 Edge Nodes",
                pause_ms=900,
            ),
        ]
    )


def _nominal_telemetry(**overrides) -> ThermodynamicTelemetry:
    base = dict(
        junction_temp_c=62.0,
        ambient_temp_c=31.0,
        power_draw_w=34.5,
        pcm_melt_fraction=0.35,
        hours_below_pcm_freeze_last_24h=8.0,
        qpu_minutes_remaining=7.5,
        reasoning_tokens_used=640,
        turn_count=2,
    )
    base.update(overrides)
    return ThermodynamicTelemetry(**base)


def test_approved_run_and_hash_chain_integrity(tmp_path):
    ledger = HashChainedAuditLedger(tmp_path / "audit_log.db")
    guard = PolicyGuard(ledger=ledger)

    req = PolicyEvaluationRequest(
        request_id="req-001",
        in_scope=True,
        cited_policy_ids=["SOP-12H-CAP", "SOP-ICU-RATIO"],
        known_policy_ids=["SOP-12H-CAP", "SOP-ICU-RATIO", "SOP-VENT-15PCT"],
        confidence=0.92,
        telemetry=_nominal_telemetry(),
        brief=_valid_brief(),
    )
    verdict = guard.evaluate(req)

    assert verdict.decision == "APPROVED"
    assert verdict.approved is True
    assert verdict.requires_hitl is False
    assert ledger.verify_chain() is True


def test_dual_register_schema_rejections():
    with pytest.raises(ValidationError):
        DualRegisterNode(
            node_id="Bad-1",
            listener_bridge="Sealed metal boxes easily replace every single fragile fan.",
            precision_anchor_uri="urn:glassbox:edge:ip67_pcm_enclosure:v2.0",
            applied_domain="Edge",
        )

    with pytest.raises(ValidationError):
        DualRegisterNode(
            node_id="Bad-2",
            listener_bridge="Qubits resist cryogenic decoherence.",
            precision_anchor_uri="urn:glassbox:cryo:dilution_guard:v2.0",
            applied_domain="Quantum",
        )

    valid_nodes = _valid_brief().nodes
    with pytest.raises(ValidationError):
        DualRegisterBrief(nodes=valid_nodes[:2])

    with pytest.raises(ValidationError):
        DualRegisterNode(
            node_id="Bad-3",
            listener_bridge="Sealed metal boxes replace fragile fans.",
            precision_anchor_uri="urn:glassbox:edge:ip67_pcm_enclosure:v2.0",
            applied_domain="Edge",
            injected_field="blocked",
        )


@pytest.mark.parametrize(
    "value,expected_ok",
    [
        (0.549, False),
        (0.55 - 1e-16, False),
        (0.550, False),
        (0.849, False),
        (0.850, True),
        (1.000, True),
        (float("nan"), False),
        (float("inf"), False),
        (float("-inf"), False),
        (-0.01, False),
        (1.01, False),
    ],
)
def test_ieee754_confidence_boundaries(value, expected_ok):
    ok, _ = evaluate_confidence_gate(value)
    assert ok is expected_ok


def test_thermodynamic_veto_and_tier0_failsafe():
    guard = PolicyGuard()

    veto_req = PolicyEvaluationRequest(
        request_id="req-thermo-1",
        in_scope=True,
        cited_policy_ids=["SOP-12H-CAP"],
        known_policy_ids=["SOP-12H-CAP"],
        confidence=0.95,
        operator_reachable=True,
        telemetry=_nominal_telemetry(
            junction_temp_c=88.5,
            hours_below_pcm_freeze_last_24h=0.5,
            reasoning_tokens_used=2500,
        ),
    )
    veto_verdict = guard.evaluate(veto_req)
    assert veto_verdict.decision == "THERMODYNAMIC_VETO"
    assert any("JUNCTION_TEMP_HIGH" in r for r in veto_verdict.reasons)
    assert any("PCM_FREEZE_RESET_UNMET" in r for r in veto_verdict.reasons)
    assert any("REASONING_TOKEN_CAP_EXCEEDED" in r for r in veto_verdict.reasons)

    offline_req = veto_req.model_copy(
        update={"request_id": "req-thermo-2", "operator_reachable": False}
    )
    offline_verdict = guard.evaluate(offline_req)
    assert offline_verdict.decision == "TIER0_FAILSAFE"
    assert offline_verdict.tier0_failsafe_active is True


def test_out_of_scope_and_hallucinated_citation_refusal():
    guard = PolicyGuard()
    req = PolicyEvaluationRequest(
        request_id="req-refuse-1",
        in_scope=False,
        cited_policy_ids=["FAKE-CLINICAL-RX-RULE"],
        known_policy_ids=["SOP-12H-CAP"],
        confidence=0.99,
        telemetry=_nominal_telemetry(),
    )
    verdict = guard.evaluate(req)
    assert verdict.decision == "INSUFFICIENT_POLICY_DATA"
    assert verdict.approved is False


def test_hash_chain_detects_tampering(tmp_path):
    db_file = tmp_path / "tamper.db"
    ledger = HashChainedAuditLedger(db_file)
    guard = PolicyGuard(ledger=ledger)

    for idx in range(2):
        guard.evaluate(
            PolicyEvaluationRequest(
                request_id=f"req-{idx}",
                in_scope=True,
                cited_policy_ids=["SOP-12H-CAP"],
                known_policy_ids=["SOP-12H-CAP"],
                confidence=0.91,
                telemetry=_nominal_telemetry(),
            )
        )
    assert ledger.verify_chain() is True

    conn = sqlite3.connect(db_file)
    conn.execute("UPDATE audit_events SET decision = 'APPROVED' WHERE id = 1")
    conn.execute("UPDATE audit_events SET request_id = 'forged-id' WHERE id = 1")
    conn.commit()
    conn.close()

    assert ledger.verify_chain() is False
