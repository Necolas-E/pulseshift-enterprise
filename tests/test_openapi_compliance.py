from __future__ import annotations

import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

from policyguard_edge.api import create_app

SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _collect_31_violations(node: Any, path: str = "root") -> list[str]:
    """Recursively verify zero OpenAPI 3.1-only constructs remain in the schema."""
    violations: list[str] = []
    if isinstance(node, list):
        for idx, item in enumerate(node):
            violations.extend(_collect_31_violations(item, f"{path}[{idx}]"))
    elif isinstance(node, dict):
        if node.get("type") == "null":
            violations.append(f"{path}: found type='null'")
        if isinstance(node.get("type"), list):
            violations.append(f"{path}: found 3.1 array type={node['type']}")
        if "const" in node:
            violations.append(f"{path}: found JSON Schema 2020-12 'const'")
        if "examples" in node:
            violations.append(f"{path}: found 3.1 'examples' keyword")
        if "$ref" in node and len(node) > 1:
            violations.append(
                f"{path}: found sibling keys beside $ref ({list(node.keys())})"
            )
        for key, val in node.items():
            violations.extend(_collect_31_violations(val, f"{path}.{key}"))
    return violations


def _nominal_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "request_id": "api-req-001",
        "in_scope": True,
        "cited_policy_ids": ["SOP-12H-CAP"],
        "known_policy_ids": ["SOP-12H-CAP", "SOP-ICU-RATIO"],
        "hard_rule_violations": [],
        "confidence": 0.93,
        "operator_reachable": True,
        "telemetry": {
            "junction_temp_c": 61.5,
            "ambient_temp_c": 29.0,
            "power_draw_w": 32.0,
            "pcm_melt_fraction": 0.30,
            "hours_below_pcm_freeze_last_24h": 7.5,
            "qpu_minutes_remaining": 6.0,
            "reasoning_tokens_used": 512,
            "turn_count": 1,
        },
        "brief": {
            "nodes": [
                {
                    "node_id": "Trunk-0",
                    "listener_bridge": "Strict shells protect fragile computing states.",
                    "precision_anchor_uri": "urn:glassbox:arch:multi_scale_isolation:v2.0",
                    "applied_domain": "Core Mandate",
                    "pause_ms": 1100,
                },
                {
                    "node_id": "Branch-1",
                    "listener_bridge": "Error codes protect fragile quantum states.",
                    "precision_anchor_uri": "urn:glassbox:qec:surface_qldpc_codes:v2.0",
                    "applied_domain": "Fault-Tolerant Qubits",
                    "pause_ms": 1400,
                },
                {
                    "node_id": "Branch-2",
                    "listener_bridge": "Sealed metal boxes replace fragile fans.",
                    "precision_anchor_uri": "urn:glassbox:edge:ip67_pcm_enclosure:v2.0",
                    "applied_domain": "Tier 1 Edge Nodes",
                    "pause_ms": 900,
                },
            ]
        },
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def client(tmp_path) -> TestClient:
    app = create_app(
        db_path=tmp_path / "test_audit.db",
        public_url="https://edge-guard.example.com/",
    )
    return TestClient(app)


def test_openapi_303_watsonx_orchestrate_compliance(client: TestClient) -> None:
    res = client.get("/openapi.json")
    assert res.status_code == 200
    spec = res.json()

    assert spec["openapi"] == "3.0.3"

    servers = spec.get("servers", [])
    assert len(servers) == 1
    assert servers[0]["url"] == "https://edge-guard.example.com"
    assert "{" not in servers[0]["url"]

    violations = _collect_31_violations(spec)
    assert violations == [], f"OpenAPI 3.1 violations found: {violations}"

    for path_key, path_item in spec["paths"].items():
        for method, operation in path_item.items():
            op_id = operation.get("operationId", "")
            assert SNAKE_CASE_RE.match(op_id), (
                f"{method.upper()} {path_key} has non-snake_case operationId: {op_id!r}"
            )

    telemetry_props = spec["components"]["schemas"]["ThermodynamicTelemetry"]["properties"]
    qpu_prop = telemetry_props["qpu_minutes_remaining"]
    assert qpu_prop["type"] == "number"
    assert qpu_prop["nullable"] is True

    req_props = spec["components"]["schemas"]["PolicyEvaluationRequest"]["properties"]
    brief_prop = req_props["brief"]
    assert brief_prop["nullable"] is True
    assert brief_prop["allOf"] == [{"$ref": "#/components/schemas/DualRegisterBrief"}]


def test_health_and_nominal_evaluation_with_chain_verify(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["openapi_version"] == "3.0.3"

    eval_res = client.post("/evaluate-governance", json=_nominal_payload())
    assert eval_res.status_code == 200
    body = eval_res.json()
    assert body["decision"] == "APPROVED"
    assert body["approved"] is True
    assert body["requires_hitl"] is False

    verify_res = client.get("/audit/verify")
    assert verify_res.status_code == 200
    assert verify_res.json()["chain_valid"] is True


def test_http_governance_veto_failsafe_and_confidence_gates(client: TestClient) -> None:
    low_conf = client.post("/evaluate-governance", json=_nominal_payload(confidence=1.4))
    assert low_conf.status_code == 200
    assert low_conf.json()["decision"] == "PENDING_HUMAN_APPROVAL"

    hot = _nominal_payload(operator_reachable=False)
    hot["telemetry"]["junction_temp_c"] = 91.0
    failsafe = client.post("/evaluate-governance", json=hot)
    assert failsafe.status_code == 200
    assert failsafe.json()["decision"] == "TIER0_FAILSAFE"
    assert failsafe.json()["tier0_failsafe_active"] is True

    refused = client.post("/evaluate-governance", json=_nominal_payload(in_scope=False))
    assert refused.status_code == 200
    assert refused.json()["decision"] == "INSUFFICIENT_POLICY_DATA"


def test_http_rejects_extra_fields_and_invalid_listener_bridge(client: TestClient) -> None:
    injected = _nominal_payload(unexpected_key="blocked")
    assert client.post("/evaluate-governance", json=injected).status_code == 422

    bad_bridge = _nominal_payload()
    bad_bridge["brief"]["nodes"][0]["listener_bridge"] = (
        "Strict metal shells always protect every fragile computing state."
    )
    assert client.post("/evaluate-governance", json=bad_bridge).status_code == 422
