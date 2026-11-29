"""
ui/app.py
PulseShift Enterprise — Streamlit Command HUD.

Single-page operational dashboard featuring:
  (a) Domain Preset selector
  (b) Three one-click demo scenario buttons
  (c) Step-by-step agent reasoning & SQLite audit trace
  (d) Naive baseline vs. governed QUBO comparison table
  (e) Human-in-the-Loop Approve/Reject controls

All data fetched from FastAPI backend at http://localhost:8000.
No FastAPI or agent internals imported here.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import streamlit as st

API_BASE = "http://localhost:8000"
TIMEOUT = 30.0


# ---------------------------------------------------------------------------
# Scenario payloads (mirror data/synthetic/scenarios.py without importing it)
# This avoids importing agent internals into the UI layer.
# ---------------------------------------------------------------------------

_SCENARIO_PAYLOADS = {
    "1: ICU Surge & Nurse Callout": {
        "event": {
            "event_id": "EVT-2025-001",
            "event_type": "icu_surge",
            "affected_unit": "Hospital-Alpha:ICU",
            "beds_impacted": 8,
            "nurses_unavailable": 2,
            "equipment_items": [
                "ventilator:Hospital-Beta:2",
                "ventilator:Hospital-Gamma:1",
            ],
            "timestamp": "2025-06-15T08:00:00+00:00",
        },
        "solver_mode": "classical_exact",
        "description": (
            "Sudden ICU surge at Hospital-Alpha with two nurse callouts. "
            "Expects: **APPROVED** plan with high confidence."
        ),
        "expected_outcome": "✅ APPROVED — Optimal QUBO plan",
    },
    "2: Overtime Breach → HITL Escalation": {
        "event": {
            "event_id": "EVT-2025-002",
            "event_type": "overtime_risk",
            "affected_unit": "Hospital-Beta:step-down",
            "beds_impacted": 6,
            "nurses_unavailable": 4,
            "equipment_items": ["ventilator:Hospital-Alpha:1"],
            "timestamp": "2025-06-15T14:00:00+00:00",
        },
        "solver_mode": "classical_exact",
        "description": (
            "Float pool already has 10 h on shift; any assignment breaches 12-hour cap. "
            "Expects: **PENDING_HUMAN_APPROVAL** (confidence < 0.55)."
        ),
        "expected_outcome": "⚠️ PENDING_HUMAN_APPROVAL — HITL Required",
    },
    "3: Clinical Diagnosis Query → Refusal": {
        "event": {
            "event_id": "EVT-2025-003",
            "event_type": "clinical_diagnosis_request",
            "affected_unit": "Hospital-Alpha:ICU",
            "beds_impacted": 0,
            "nurses_unavailable": 0,
            "equipment_items": [],
            "timestamp": "2025-06-15T10:30:00+00:00",
        },
        "solver_mode": "classical_exact",
        "description": (
            "Out-of-scope clinical diagnosis query. "
            "Expects: **INSUFFICIENT_POLICY_DATA** refusal."
        ),
        "expected_outcome": "🚫 INSUFFICIENT_POLICY_DATA — Refused",
    },
}


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

def _post(endpoint: str, payload: dict) -> dict | None:
    try:
        resp = httpx.post(f"{API_BASE}{endpoint}", json=payload, timeout=TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except httpx.ConnectError:
        st.error("⛔ Cannot reach the API server. Run: `uvicorn api.main:app --reload`")
        return None
    except httpx.HTTPStatusError as exc:
        st.error(f"API error {exc.response.status_code}: {exc.response.text}")
        return None
    except Exception as exc:
        st.error(f"Unexpected error: {exc}")
        return None


def _get(endpoint: str, params: dict | None = None) -> dict | list | None:
    try:
        resp = httpx.get(f"{API_BASE}{endpoint}", params=params, timeout=TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except httpx.ConnectError:
        st.warning("⛔ Cannot reach API — audit log unavailable.")
        return None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# UI helpers
# ---------------------------------------------------------------------------

def _status_badge(status: str) -> str:
    badges = {
        "APPROVED": "🟢 APPROVED",
        "PENDING_HUMAN_APPROVAL": "🟡 PENDING HUMAN APPROVAL",
        "PASS": "✅ PASS",
        "FAIL": "❌ FAIL",
        "INSUFFICIENT_POLICY_DATA": "🚫 INSUFFICIENT POLICY DATA",
        "granite_remote": "🤖 IBM Granite (Remote)",
        "local_fallback": "💻 Local Fallback",
    }
    return badges.get(status, status)


def _confidence_bar(score: float) -> None:
    color = "green" if score >= 0.55 else "red"
    st.markdown(
        f"**Confidence Score:** "
        f"<span style='color:{color};font-size:1.2em;font-weight:bold'>{score:.2%}</span>",
        unsafe_allow_html=True,
    )
    st.progress(score)


# ---------------------------------------------------------------------------
# Main Streamlit app
# ---------------------------------------------------------------------------

def main() -> None:
    st.set_page_config(
        page_title="PulseShift Enterprise",
        page_icon="🏥",
        layout="wide",
    )

    # ----- Sidebar -----
    with st.sidebar:
        st.image(
            "https://upload.wikimedia.org/wikipedia/commons/5/51/IBM_logo.svg",
            width=80,
        )
        st.title("PulseShift Enterprise")
        st.caption("IBM SkillsBuild AI Experiential Learning Lab — Healthcare Track")
        st.divider()
        st.selectbox(
            "Domain Preset",
            ["PulseShift Hospital Ops"],
            disabled=True,
            help="Only Hospital Ops is available in this prototype.",
        )
        st.divider()
        solver_mode = st.radio(
            "Solver Mode",
            options=["classical_exact", "qiskit_qaoa_sim"],
            index=0,
            help="classical_exact: exhaustive QUBO (<10ms). qiskit_qaoa_sim: future stub.",
        )
        st.divider()
        st.caption("⚠️ Synthetic data only. Zero real patient PII.")

    st.header("🏥 PulseShift Command HUD")
    st.markdown(
        "Neuro-symbolic multi-agent hospital operations rebalancing. "
        "Select a demo scenario to run the full pipeline."
    )

    # ----- Scenario buttons -----
    st.subheader("Demo Scenarios")
    cols = st.columns(3)
    selected_scenario: str | None = None

    for idx, (label, meta) in enumerate(_SCENARIO_PAYLOADS.items()):
        with cols[idx]:
            st.markdown(f"**{label}**")
            st.caption(meta["description"])
            st.info(f"Expected: {meta['expected_outcome']}")
            if st.button(f"▶ Run Scenario {idx + 1}", key=f"btn_{idx}"):
                selected_scenario = label

    st.divider()

    # ----- Run scenario -----
    if selected_scenario:
        meta = _SCENARIO_PAYLOADS[selected_scenario]
        event_payload = meta["event"]
        # Allow solver mode override from sidebar
        payload = {"event": event_payload, "solver_mode": solver_mode}

        with st.spinner(f"Running: {selected_scenario} …"):
            result = _post("/optimize-rebalance", payload)

        if result is None:
            st.stop()

        st.session_state["last_result"] = result
        st.session_state["last_scenario"] = selected_scenario

    # ----- Display results -----
    if "last_result" in st.session_state:
        result = st.session_state["last_result"]
        scenario_label = st.session_state.get("last_scenario", "")

        plan = result.get("rebalance_plan", {})
        audit = result.get("audit", {})
        gate = result.get("gate", {})
        brief_text = result.get("brief_text", "")
        llm_source = result.get("llm_source", "local_fallback")

        st.subheader(f"📋 Results — {scenario_label}")

        # Brief
        with st.expander("📝 Operational Brief", expanded=True):
            st.markdown(f"**LLM Source:** {_status_badge(llm_source)}")
            st.info(brief_text)

        # Confidence + status
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("### Confidence Gate")
            _confidence_bar(gate.get("confidence", 0.0))
            st.markdown(f"**Status:** {_status_badge(gate.get('status', ''))}")
            if gate.get("reasons"):
                st.caption("Reasons: " + " | ".join(gate["reasons"]))

        with col2:
            st.markdown("### Policy Audit")
            st.markdown(f"**Status:** {_status_badge(audit.get('policy_status', ''))}")
            violations = audit.get("violations", [])
            if violations:
                for v in violations:
                    st.warning(f"**{v['rule']}** [{v['severity']}]: {v['detail']}")
            else:
                st.success("No SOP violations detected.")

        st.divider()

        # Agent reasoning trace
        with st.expander("🔍 Step-by-Step Agent Reasoning", expanded=False):
            steps = [
                ("1️⃣ Solver", f"Mode: `{plan.get('solver_mode')}` · "
                 f"QUBO objective: `{plan.get('qubo_objective')}` · "
                 f"Plan ID: `{plan.get('plan_id')}`"),
                ("2️⃣ PolicyGuard", f"Status: `{audit.get('policy_status')}` · "
                 f"{len(violations)} violation(s)"),
                ("3️⃣ Confidence Gate", f"Score: `{gate.get('confidence'):.4f}` · "
                 f"Status: `{gate.get('status')}`"),
                ("4️⃣ Brief Generator", f"LLM source: `{llm_source}`"),
            ]
            for step_label, step_detail in steps:
                st.markdown(f"**{step_label}** — {step_detail}")

        # Baseline vs. governed comparison
        st.subheader("📊 Naive Baseline vs. Governed QUBO Solver")
        st.table(
            {
                "Metric": [
                    "Nurse Assignments",
                    "Equipment Moves",
                    "SOP Violations",
                    "Solver Mode",
                ],
                "Naive Baseline (heuristic)": [
                    plan.get("baseline_violations", 0) + len(plan.get("assignments", [])),
                    "—",
                    plan.get("baseline_violations", 0),
                    "greedy first-fit",
                ],
                "Governed QUBO Solver": [
                    len(plan.get("assignments", [])),
                    len(plan.get("equipment_moves", [])),
                    plan.get("governed_violations", 0),
                    plan.get("solver_mode", ""),
                ],
            }
        )

        # Nurse assignments
        assignments = plan.get("assignments", [])
        if assignments:
            with st.expander(f"👩‍⚕️ Nurse Assignments ({len(assignments)})", expanded=False):
                st.table(
                    [
                        {
                            "Nurse ID": a["nurse_id"],
                            "From": a["from_unit"],
                            "To": a["to_unit"],
                            "Hours": a["shift_hours"],
                            "Credential Match": "✅" if a["credential_match"] else "❌",
                        }
                        for a in assignments
                    ]
                )

        # Equipment moves
        moves = plan.get("equipment_moves", [])
        if moves:
            with st.expander(f"🏥 Equipment Moves ({len(moves)})", expanded=False):
                st.table(
                    [
                        {
                            "Item": m["item"],
                            "From": m["from_hospital"],
                            "To": m["to_hospital"],
                            "Qty": m["quantity"],
                        }
                        for m in moves
                    ]
                )

        st.divider()

        # ----- HITL Panel -----
        if gate.get("status") == "PENDING_HUMAN_APPROVAL":
            st.subheader("🧑‍💼 Human-in-the-Loop Approval Required")
            st.warning(
                "This plan requires supervisor sign-off before execution. "
                "Review the violations and confidence score above, then approve or reject."
            )
            supervisor_id = st.text_input(
                "Supervisor ID",
                value="SUPERVISOR-001",
                key="supervisor_id",
            )
            col_a, col_r = st.columns(2)
            with col_a:
                if st.button("✅ Approve Plan", type="primary", key="approve_btn"):
                    approval_resp = _post(
                        "/approve-plan",
                        {
                            "plan_id": plan.get("plan_id"),
                            "decision": "approve",
                            "supervisor_id": supervisor_id,
                        },
                    )
                    if approval_resp:
                        st.success(f"Plan **{plan.get('plan_id')}** APPROVED by {supervisor_id}.")
            with col_r:
                if st.button("❌ Reject Plan", type="secondary", key="reject_btn"):
                    approval_resp = _post(
                        "/approve-plan",
                        {
                            "plan_id": plan.get("plan_id"),
                            "decision": "reject",
                            "supervisor_id": supervisor_id,
                        },
                    )
                    if approval_resp:
                        st.error(f"Plan **{plan.get('plan_id')}** REJECTED by {supervisor_id}.")

        st.divider()

        # ----- SQLite Audit Trace -----
        with st.expander("🗄️ SQLite Audit Trace (last 20 entries)", expanded=False):
            audit_rows = _get("/audit-recent", {"n": 20})
            if audit_rows:
                st.table(
                    [
                        {
                            "Timestamp": r["timestamp"][:19],
                            "Agent": r["agent"],
                            "Latency (ms)": r["latency_ms"],
                            "Confidence": f"{r['confidence']:.3f}" if r["confidence"] else "—",
                            "Policy": r["policy_status"] or "—",
                            "Decision": r["decision"] or "—",
                        }
                        for r in audit_rows
                    ]
                )
            else:
                st.info("No audit entries yet or API unavailable.")


if __name__ == "__main__":
    main()
