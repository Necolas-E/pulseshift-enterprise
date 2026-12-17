from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from policyguard_edge.audit_ledger import HashChainedAuditLedger
from policyguard_edge.guard import PolicyGuard
from policyguard_edge.schemas import DualRegisterBrief, PolicyEvaluationRequest

SERVER_INFO = {
    "name": "policyguard-edge-mcp",
    "version": "0.1.0",
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "evaluate_governance",
        "description": (
            "Evaluate a request through deterministic scope/citation subordination, "
            "thermodynamic/compute veto checks, and IEEE-754 confidence/HITL/Tier-0 fail-safe gates."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "request": {"type": "object"},
            },
            "required": ["request"],
            "additionalProperties": False,
        },
    },
    {
        "name": "validate_dual_register_brief",
        "description": (
            "Validate a DualRegisterBrief enforcing B in {3, 5, 7} nodes, "
            "<=6-word jargon-free listener_bridge strings, and valid precision_anchor_uri URNs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "brief": {"type": "object"},
            },
            "required": ["brief"],
            "additionalProperties": False,
        },
    },
    {
        "name": "verify_audit_chain",
        "description": "Verify SHA-256 hash-chain integrity across the SQLite WAL audit ledger.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
]


class PolicyGuardMCPServer:
    """JSON-RPC 2.0 stdio MCP server wrapping PolicyGuard and HashChainedAuditLedger."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        resolved_db = Path(
            db_path or os.environ.get("POLICYGUARD_DB_PATH", "audit_log.db")
        )
        self.ledger = HashChainedAuditLedger(resolved_db)
        self.guard = PolicyGuard(ledger=self.ledger)

    def _tool_result(self, payload: dict[str, Any], is_error: bool = False) -> dict[str, Any]:
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(payload, indent=2, default=str),
                }
            ],
            "isError": is_error,
        }

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = arguments or {}

        if name == "evaluate_governance":
            raw_req = args.get("request")
            if not isinstance(raw_req, dict):
                return self._tool_result(
                    {"error": "INVALID_ARGUMENTS", "detail": "'request' must be a JSON object."},
                    is_error=True,
                )
            try:
                req = PolicyEvaluationRequest.model_validate(raw_req)
                verdict = self.guard.evaluate(req)
                return self._tool_result(verdict.model_dump(mode="json"), is_error=False)
            except ValidationError as exc:
                return self._tool_result(
                    {"error": "SCHEMA_VALIDATION_FAILED", "details": exc.errors()},
                    is_error=True,
                )

        if name == "validate_dual_register_brief":
            raw_brief = args.get("brief")
            if not isinstance(raw_brief, dict):
                return self._tool_result(
                    {"error": "INVALID_ARGUMENTS", "detail": "'brief' must be a JSON object."},
                    is_error=True,
                )
            try:
                brief = DualRegisterBrief.model_validate(raw_brief)
                return self._tool_result(
                    {
                        "valid": True,
                        "node_count": len(brief.nodes),
                        "brief": brief.model_dump(mode="json"),
                    },
                    is_error=False,
                )
            except ValidationError as exc:
                return self._tool_result(
                    {"valid": False, "error": "SCHEMA_VALIDATION_FAILED", "details": exc.errors()},
                    is_error=True,
                )

        if name == "verify_audit_chain":
            return self._tool_result(
                {
                    "chain_valid": self.ledger.verify_chain(),
                    "ledger_path": str(self.ledger.db_path),
                },
                is_error=False,
            )

        return self._tool_result(
            {"error": "UNKNOWN_TOOL", "tool_name": name},
            is_error=True,
        )

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        msg_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "notifications/initialized":
            return None

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}

        if method == "tools/call":
            if not isinstance(params, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": "Invalid params object"},
                }
            tool_name = params.get("name")
            arguments = params.get("arguments")
            if not isinstance(tool_name, str):
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": "Missing tool name"},
                }
            if arguments is not None and not isinstance(arguments, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": "Tool arguments must be an object"},
                }
            result = self.call_tool(tool_name, arguments)
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def serve_stdio(self, input_stream: Any = None, output_stream: Any = None) -> None:
        in_fp = input_stream if input_stream is not None else sys.stdin
        out_fp = output_stream if output_stream is not None else sys.stdout

        for line in in_fp:
            raw = line.strip()
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                out_fp.write(json.dumps(err_resp) + "\n")
                out_fp.flush()
                continue

            if not isinstance(parsed, dict):
                continue

            response = self.handle_message(parsed)
            if response is not None:
                out_fp.write(json.dumps(response) + "\n")
                out_fp.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run PolicyGuard Edge MCP stdio server."
    )
    parser.add_argument(
        "--db-path",
        default=os.environ.get("POLICYGUARD_DB_PATH", "audit_log.db"),
        help="Path to SQLite WAL audit ledger.",
    )
    args = parser.parse_args(argv)
    server = PolicyGuardMCPServer(db_path=args.db_path)
    server.serve_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
