from __future__ import annotations

import argparse
import copy
import os
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from pydantic import BaseModel, ConfigDict

from policyguard_edge.audit_ledger import HashChainedAuditLedger
from policyguard_edge.guard import PolicyGuard
from policyguard_edge.schemas import GovernanceVerdict, PolicyEvaluationRequest


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    service: str
    openapi_version: str
    ledger_enabled: bool


class AuditVerifyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chain_valid: bool
    ledger_path: str


def _normalize_schema_node_to_303(node: Any) -> Any:
    """Recursively convert OpenAPI 3.1 / JSON Schema 2020-12 constructs to OpenAPI 3.0.3."""
    if isinstance(node, list):
        return [_normalize_schema_node_to_303(item) for item in node]

    if not isinstance(node, dict):
        return node

    out: dict[str, Any] = {
        k: _normalize_schema_node_to_303(v)
        for k, v in node.items()
        if k not in {"$schema", "examples"}
    }

    if "const" in out:
        out["enum"] = [out.pop("const")]

    if isinstance(out.get("exclusiveMinimum"), (int, float)) and not isinstance(
        out.get("exclusiveMinimum"), bool
    ):
        out["minimum"] = out.pop("exclusiveMinimum")
        out["exclusiveMinimum"] = True

    if isinstance(out.get("exclusiveMaximum"), (int, float)) and not isinstance(
        out.get("exclusiveMaximum"), bool
    ):
        out["maximum"] = out.pop("exclusiveMaximum")
        out["exclusiveMaximum"] = True

    if isinstance(out.get("type"), list):
        non_null_types = [t for t in out["type"] if t != "null"]
        has_null = "null" in out["type"]
        if len(non_null_types) == 1:
            out["type"] = non_null_types[0]
            if has_null:
                out["nullable"] = True

    for union_key in ("anyOf", "oneOf"):
        variants = out.get(union_key)
        if not isinstance(variants, list):
            continue
        null_variants = [v for v in variants if v == {"type": "null"}]
        non_null_variants = [v for v in variants if v != {"type": "null"}]
        if null_variants and len(non_null_variants) == 1:
            target = copy.deepcopy(non_null_variants[0])
            out.pop(union_key)
            if "$ref" in target and len(target) == 1:
                out["allOf"] = [target]
                out["nullable"] = True
            else:
                out.update(target)
                out["nullable"] = True

    return out


def build_openapi_303_schema(app: FastAPI, public_url: str) -> dict[str, Any]:
    """Generate a strict OpenAPI 3.0.3 document compatible with IBM watsonx Orchestrate."""
    raw_schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    normalized = _normalize_schema_node_to_303(raw_schema)
    normalized["openapi"] = "3.0.3"
    normalized["servers"] = [{"url": public_url.rstrip("/")}]
    return normalized


def create_app(
    db_path: str | Path | None = None,
    public_url: str | None = None,
) -> FastAPI:
    resolved_db = Path(
        db_path or os.environ.get("POLICYGUARD_DB_PATH", "audit_log.db")
    )
    resolved_url = public_url or os.environ.get(
        "POLICYGUARD_PUBLIC_URL", "http://localhost:8000"
    )

    ledger = HashChainedAuditLedger(resolved_db)
    guard = PolicyGuard(ledger=ledger)

    app = FastAPI(
        title="PolicyGuard Edge Governance API",
        version="0.1.0",
        description=(
            "Deterministic governance, Dual-Register bandwidth enforcement, "
            "and Thermodynamic/Compute Veto checkpoint for IBM watsonx Orchestrate "
            "Custom Controls and Tier 1 edge nodes."
        ),
    )

    @app.get(
        "/health",
        response_model=HealthResponse,
        operation_id="check_health",
        summary="Verify service readiness and audit ledger status.",
    )
    def check_health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service="policyguard-edge",
            openapi_version="3.0.3",
            ledger_enabled=True,
        )

    @app.post(
        "/evaluate-governance",
        response_model=GovernanceVerdict,
        operation_id="evaluate_governance",
        summary="Run Axiomatic Subordination, Thermodynamic Veto, and Confidence Gates.",
    )
    def evaluate_governance(payload: PolicyEvaluationRequest) -> GovernanceVerdict:
        return guard.evaluate(payload)

    @app.get(
        "/audit/verify",
        response_model=AuditVerifyResponse,
        operation_id="verify_audit_chain",
        summary="Verify SHA-256 hash-chain integrity across all recorded audit events.",
    )
    def verify_audit_chain() -> AuditVerifyResponse:
        return AuditVerifyResponse(
            chain_valid=ledger.verify_chain(),
            ledger_path=str(resolved_db),
        )

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        app.openapi_schema = build_openapi_303_schema(app, resolved_url)
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
    return app


app = create_app()


def export_openapi_cli(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Export OpenAPI 3.0.3 YAML specification for IBM watsonx Orchestrate."
    )
    parser.add_argument(
        "--output",
        default="openapi_3_0_3.yaml",
        help="Destination YAML file path (default: openapi_3_0_3.yaml).",
    )
    parser.add_argument(
        "--server-url",
        default=os.environ.get("POLICYGUARD_PUBLIC_URL", "http://localhost:8000"),
        help="Single unparameterized server URL to embed in the spec.",
    )
    args = parser.parse_args(argv)

    export_app = create_app(
        db_path=Path(os.environ.get("POLICYGUARD_DB_PATH", "audit_log.db")),
        public_url=args.server_url,
    )
    spec = export_app.openapi()
    out_path = Path(args.output)
    out_path.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    print(f"Exported OpenAPI {spec['openapi']} spec to {out_path.resolve()}")
