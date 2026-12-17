from __future__ import annotations

import io
import json

from policyguard_edge.mcp_server import PolicyGuardMCPServer


def _valid_brief_dict() -> dict:
    return {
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
                "applied_domain": "Quantum Error Correction",
                "pause_ms": 1300,
            },
            {
                "node_id": "Branch-2",
                "listener_bridge": "Sealed metal boxes replace fragile fans.",
                "precision_anchor_uri": "urn:glassbox:edge:ip67_pcm_enclosure:v2.0",
                "applied_domain": "Tier 1 Edge Nodes",
                "pause_ms": 950,
            },
        ]
    }


def _valid_request_dict(**overrides) -> dict:
    base = {
        "request_id": "mcp-req-001",
        "in_scope": True,
        "cited_policy_ids": ["SOP-12H-CAP"],
        "known_policy_ids": ["SOP-12H-CAP"],
        "hard_rule_violations": [],
        "confidence": 0.94,
        "operator_reachable": True,
        "telemetry": {
            "junction_temp_c": 60.0,
            "ambient_temp_c": 28.0,
            "power_draw_w": 30.0,
            "pcm_melt_fraction": 0.25,
            "hours_below_pcm_freeze_last_24h": 6.0,
            "qpu_minutes_remaining": 5.0,
            "reasoning_tokens_used": 400,
            "turn_count": 1,
        },
        "brief": _valid_brief_dict(),
    }
    base.update(overrides)
    return base


def test_mcp_initialize_and_tools_list(tmp_path) -> None:
    server = PolicyGuardMCPServer(db_path=tmp_path / "mcp_audit.db")

    init_resp = server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    )
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "policyguard-edge-mcp"

    list_resp = server.handle_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    )
    assert list_resp is not None
    names = {t["name"] for t in list_resp["result"]["tools"]}
    assert names == {
        "evaluate_governance",
        "validate_dual_register_brief",
        "verify_audit_chain",
    }


def test_mcp_evaluate_brief_validation_and_audit_verify(tmp_path) -> None:
    server = PolicyGuardMCPServer(db_path=tmp_path / "mcp_audit.db")

    eval_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "evaluate_governance",
                "arguments": {"request": _valid_request_dict()},
            },
        }
    )
    assert eval_resp is not None
    assert eval_resp["result"]["isError"] is False
    verdict = json.loads(eval_resp["result"]["content"][0]["text"])
    assert verdict["decision"] == "APPROVED"

    bad_brief = _valid_brief_dict()
    bad_brief["nodes"][0]["listener_bridge"] = (
        "Strict metal shells always protect every fragile computing state."
    )
    brief_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "validate_dual_register_brief",
                "arguments": {"brief": bad_brief},
            },
        }
    )
    assert brief_resp is not None
    assert brief_resp["result"]["isError"] is True

    verify_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "verify_audit_chain", "arguments": {}},
        }
    )
    assert verify_resp is not None
    verify_payload = json.loads(verify_resp["result"]["content"][0]["text"])
    assert verify_payload["chain_valid"] is True


def test_mcp_stdio_roundtrip(tmp_path) -> None:
    server = PolicyGuardMCPServer(db_path=tmp_path / "stdio_audit.db")
    incoming = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "verify_audit_chain", "arguments": {}},
                }
            ),
        ]
    ) + "\n"
    out = io.StringIO()
    server.serve_stdio(input_stream=io.StringIO(incoming), output_stream=out)
    lines = [json.loads(line) for line in out.getvalue().strip().splitlines()]
    assert len(lines) == 2
    assert lines[0]["id"] == 1
    assert lines[1]["id"] == 2
