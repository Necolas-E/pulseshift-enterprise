# PulseShift Enterprise — Architectural Plan

## Top-Level Overview

**Goal:** Build a fully local, 100% synthetic-data Python prototype called *PulseShift Enterprise* for the IBM SkillsBuild AI Experiential Learning Lab (Healthcare track). The system demonstrates neuro-symbolic multi-agent AI applied to hospital operational logistics (beds, float nurse teams, critical equipment) — no real patient PII, no clinical diagnosis.

**Deliverables:**
- A runnable FastAPI backend exposing an OpenAPI 3.0 spec importable by IBM watsonx Orchestrate.
- A Streamlit command HUD with three one-click demo scenarios and human-in-the-loop (HITL) controls.
- A hybrid QUBO solver with a classical exact path (`<10 ms`) and a stubbed `qiskit_qaoa_sim` mode.
- Two coordinating agents: `ShiftCommander` (supervisor) and `PolicyGuard` (collaborator/auditor).
- Full SQLite audit trail and confidence-gated human approval flow.
- A pytest test matrix covering all critical paths.

**Non-Goals:**
- No real patient data, PII, or clinical diagnosis logic.
- No cloud deployment configuration (pure local).
- No production auth/TLS layer.
- No actual quantum hardware execution (QAOA path is a simulation stub).

**Key Constraints from AGENTS.md:**
- Never read, log, or hardcode secrets — `.env` is loaded at runtime only; a deterministic local fallback activates when keys are absent.
- All synthetic data generators live in `data/synthetic/` — not inlined in tests.
- FastAPI handlers stay thin; Streamlit never imports FastAPI internals directly.

---

## Directory Tree

```
pulseshift-enterprise/
├── .env.example                  # Template — no real keys; humans fill values
├── .gitignore                    # Includes *.db, .env, .venv, __pycache__
├── .bobignore
├── AGENTS.md
├── requirements.txt              # Pinned deps: fastapi, uvicorn, streamlit,
│                                 #   pydantic, python-dotenv, numpy, scipy,
│                                 #   ibm-watsonx-ai, pytest, httpx, ruff
├── pyproject.toml                # ruff config, pytest config
│
├── configs/
│   └── pulseshift_hospital.json  # Domain rules: unit capacities, thresholds
│
├── policies/
│   └── hospital_ops_sop.md       # SOP text: shift caps, credential rules,
│                                 #   ICU ratios, ventilator/ECMO buffer rules
│
├── data/
│   └── synthetic/
│       └── scenarios.py          # Three scenario fixture generators
│
├── core/
│   ├── __init__.py
│   ├── schemas.py                # All Pydantic v2 request/response models
│   ├── solver.py                 # Hybrid QUBO solver (classical_exact + stub)
│   ├── confidence_gate.py        # Confidence score computation + HITL trigger
│   └── audit_db.py               # SQLite audit logger
│
├── agents/
│   ├── __init__.py
│   ├── shift_commander.py        # ShiftCommander supervisor agent
│   └── policy_guard.py           # PolicyGuard collaborator/auditor agent
│
├── api/
│   ├── __init__.py
│   └── main.py                   # FastAPI app: 4 endpoints + OpenAPI metadata
│
├── ui/
│   ├── __init__.py
│   └── app.py                    # Streamlit dashboard
│
└── tests/
    ├── __init__.py
    └── test_pulseshift.py        # pytest test matrix
```

---

## Pydantic Schemas (`core/schemas.py`)

All schemas use Pydantic v2 with `model_config = ConfigDict(str_strip_whitespace=True)`.

| Schema | Fields | Direction |
|---|---|---|
| `HospitalEvent` | `event_id: str`, `event_type: str`, `affected_unit: str`, `beds_impacted: int`, `nurses_unavailable: int`, `equipment_items: list[str]`, `timestamp: datetime` | API inbound |
| `RebalancePlan` | `plan_id: str`, `assignments: list[NurseAssignment]`, `equipment_moves: list[EquipmentMove]`, `solver_mode: str`, `qubo_objective: float`, `baseline_violations: int`, `governed_violations: int` | Solver output |
| `NurseAssignment` | `nurse_id: str`, `from_unit: str`, `to_unit: str`, `shift_hours: float`, `credential_match: bool` | Nested in plan |
| `EquipmentMove` | `item: str`, `from_hospital: str`, `to_hospital: str`, `quantity: int` | Nested in plan |
| `PolicyAuditResult` | `plan_id: str`, `violations: list[PolicyViolation]`, `policy_status: str` (enum: `PASS`, `FAIL`, `INSUFFICIENT_POLICY_DATA`), `audited_at: datetime` | PolicyGuard output |
| `PolicyViolation` | `rule: str`, `detail: str`, `severity: str` | Nested in audit |
| `ConfidenceGateResult` | `plan_id: str`, `confidence: float`, `status: str` (enum: `APPROVED`, `PENDING_HUMAN_APPROVAL`), `reasons: list[str]` | Gate output |
| `CommanderBrief` | `plan_id: str`, `brief_text: str`, `rebalance_plan: RebalancePlan`, `audit: PolicyAuditResult`, `gate: ConfidenceGateResult`, `llm_source: str` (enum: `granite_remote`, `local_fallback`) | Supervisor output / API response |
| `ApprovalRequest` | `plan_id: str`, `decision: str` (enum: `approve`, `reject`), `supervisor_id: str` | HITL inbound |
| `AuditLogEntry` | `entry_id: str`, `timestamp: datetime`, `agent: str`, `latency_ms: float`, `confidence: float \| None`, `policy_status: str \| None`, `decision: str \| None` | Audit DB row |

---

## Sub-Tasks

---

### Sub-Task 1 — Project Scaffolding & Config Layer

**Intent:** Establish the directory skeleton, dependency manifest, linter config, domain config JSON, and SOP policy document. This is the foundation every other sub-task builds on.

**Expected Outcomes:**
- All directories and `__init__.py` stubs exist.
- `requirements.txt` and `pyproject.toml` with ruff + pytest config are present.
- `.env.example` exists with placeholder keys; no real secrets anywhere.
- `configs/pulseshift_hospital.json` contains unit capacities, credential tiers, and threshold values.
- `policies/hospital_ops_sop.md` contains the four SOP rules in machine-parseable prose.
- `AGENTS.md` updated with actual run commands.

**Todo List:**
- [ ] Create all package directories with `__init__.py` stubs: `core/`, `agents/`, `api/`, `ui/`, `data/synthetic/`, `tests/`.
- [ ] Write `requirements.txt` pinning: `fastapi`, `uvicorn[standard]`, `streamlit`, `pydantic>=2`, `python-dotenv`, `numpy`, `scipy`, `ibm-watsonx-ai`, `pytest`, `httpx`, `ruff`.
- [ ] Write `pyproject.toml` with `[tool.ruff]` (line-length 100, select E/W/F/I) and `[tool.pytest.ini_options]` (testpaths = ["tests"]).
- [ ] Write `.env.example` with keys `WATSONX_API_KEY=`, `WATSONX_PROJECT_ID=`, `WATSONX_URL=https://us-south.ml.cloud.ibm.com` and a comment that the app runs in local-fallback mode when these are absent.
- [ ] Write `configs/pulseshift_hospital.json` encoding: hospital network (3 hospitals), unit types (ICU, step-down, general), bed counts, nurse credential tiers, shift cap (12 h), ICU ratio threshold (1:2), reserve buffer (15%).
- [ ] Write `policies/hospital_ops_sop.md` with four numbered SOP rules matching the spec, plus an explicit out-of-scope statement covering clinical diagnosis.
- [ ] Update `AGENTS.md` with the real run commands and discovered conventions.

**Relevant Context:**
- [`AGENTS.md`](pulseshift-enterprise/AGENTS.md) — mandatory workspace rules already established.
- [`configs/pulseshift_hospital.json`](pulseshift-enterprise/configs/pulseshift_hospital.json) — new file; must be human-readable JSON.

**Status:** [ ] pending

---

### Sub-Task 2 — Pydantic Schemas (`core/schemas.py`)

**Intent:** Define all data contracts as Pydantic v2 models in a single module. These schemas are the lingua franca shared by the solver, agents, API, and tests — establishing them early prevents interface drift.

**Expected Outcomes:**
- `core/schemas.py` contains every schema in the table above, importable with no circular dependencies.
- All enums use `str` base so they serialize cleanly to JSON.
- No secrets, no business logic — pure data contracts.

**Todo List:**
- [ ] Implement all Pydantic v2 models listed in the schema table above.
- [ ] Add `model_config = ConfigDict(str_strip_whitespace=True)` to each model.
- [ ] Define `PolicyStatus`, `ConfidenceStatus`, `LlmSource`, `ApprovalDecision` as `str` enums.
- [ ] Export all public symbols from `core/__init__.py`.

**Relevant Context:**
- Schema table in this plan document.
- `core/` package stub from Sub-Task 1.

**Status:** [ ] pending

---

### Sub-Task 3 — Synthetic Data Generators (`data/synthetic/scenarios.py`)

**Intent:** Provide three deterministic, seed-controlled scenario fixtures that drive demo buttons in the UI and parametrize tests. All data is synthetic hospital-ops only.

**Expected Outcomes:**
- `data/synthetic/scenarios.py` exports three functions: `scenario_icu_surge()`, `scenario_overtime_breach()`, `scenario_out_of_scope()`.
- Each returns a `HospitalEvent` (or a plain dict for the out-of-scope case that triggers the refusal path).
- Results are deterministic (fixed seeds / static fixtures) — no randomness between runs.

**Todo List:**
- [ ] Implement `scenario_icu_surge()` — returns a `HospitalEvent` with a sudden ICU bed demand spike and two nurse callouts, all within policy bounds to yield a high-confidence approvable plan.
- [ ] Implement `scenario_overtime_breach()` — returns a `HospitalEvent` whose nurse reallocation would breach the 12-hour shift cap, forcing confidence below 0.55 and triggering HITL escalation.
- [ ] Implement `scenario_out_of_scope()` — returns a dict with a clinical-diagnosis-type query string that PolicyGuard must refuse with `INSUFFICIENT_POLICY_DATA`.
- [ ] Add a module docstring explaining the synthetic-only data contract.

**Relevant Context:**
- `core/schemas.py` — `HospitalEvent` schema used as return type.
- AGENTS.md rule: synthetic data generators live here, not inlined in tests.

**Status:** [ ] pending

---

### Sub-Task 4 — Hybrid QUBO Solver (`core/solver.py`)

**Intent:** Formulate float-nurse and equipment reallocation as a binary QUBO problem. Provide a fast classical exact solver (target `<10 ms`) and a stubbed `qiskit_qaoa_sim` mode. Include a naive baseline heuristic for comparison.

**Expected Outcomes:**
- `core/solver.py` exports `solve(event: HospitalEvent, mode: str) -> RebalancePlan`.
- `mode="classical_exact"` runs `scipy.optimize` or direct numpy QUBO minimization and returns in `<10 ms` for the demo network size.
- `mode="qiskit_qaoa_sim"` returns the same interface but logs that it is using the simulation stub (actual Qiskit integration is a future extension point, clearly documented in a `# FUTURE:` comment).
- Returns a `RebalancePlan` including `baseline_violations` (count from naive heuristic) and `governed_violations` (from QUBO solution), demonstrating improvement.
- The Q matrix construction respects: ICU credential constraints, shift-hour cap, 1:2 ICU ratio, 15% equipment reserve.

**Todo List:**
- [ ] Implement `_build_qubo_matrix(event, config)` that encodes hospital assignments as binary variables with penalty terms for each SOP constraint.
- [ ] Implement `_classical_exact_solve(Q)` using `scipy.optimize.minimize` (brute-force for small N) or exhaustive binary enumeration — confirm sub-10 ms on demo data.
- [ ] Implement `_naive_baseline(event, config)` — greedy first-fit assignment ignoring overtime and ratio constraints; count resulting violations.
- [ ] Implement `_qaoa_stub(Q)` that returns the classical result while emitting a warning that QAOA simulation is a future stub.
- [ ] Implement top-level `solve(event, mode, config_path)` dispatcher.
- [ ] Load `configs/pulseshift_hospital.json` once at module import; expose `SOLVER_MODES = ["classical_exact", "qiskit_qaoa_sim"]`.

**Relevant Context:**
- `configs/pulseshift_hospital.json` — network topology and thresholds used to build Q matrix.
- `core/schemas.py` — `HospitalEvent`, `RebalancePlan`, `NurseAssignment`, `EquipmentMove`.

**Status:** [ ] pending

---

### Sub-Task 5 — PolicyGuard Agent (`agents/policy_guard.py`)

**Intent:** Implement the collaborator agent that audits candidate `RebalancePlan` objects against `policies/hospital_ops_sop.md`. It must be stateless, deterministic, and refuse out-of-scope queries explicitly.

**Expected Outcomes:**
- `agents/policy_guard.py` exports `PolicyGuard` class with `audit(plan: RebalancePlan, event: HospitalEvent) -> PolicyAuditResult`.
- Checks all four SOP rules; accumulates `PolicyViolation` entries.
- Returns `policy_status = "INSUFFICIENT_POLICY_DATA"` for queries outside hospital-ops scope (detected via a simple keyword/type check on the event, not an LLM call).
- Returns `policy_status = "PASS"` or `"FAIL"` for in-scope audits.
- Loads SOP thresholds from `configs/pulseshift_hospital.json` — no magic numbers hardcoded.

**Todo List:**
- [ ] Implement `_check_shift_cap(assignments, max_hours)` — flags any `NurseAssignment` with `shift_hours > 12`.
- [ ] Implement `_check_icu_credentials(assignments, config)` — flags assignments where `credential_match = False` on ICU units.
- [ ] Implement `_check_icu_ratio(assignments, event, config)` — computes nurse-to-ICU-bed ratio post-reallocation; flags if below 1:2.
- [ ] Implement `_check_equipment_reserve(equipment_moves, config)` — ensures moved equipment does not drop any hospital below 15% buffer.
- [ ] Implement `_is_out_of_scope(event)` — returns True if the event contains clinical diagnosis terminology (keyword list from policy doc).
- [ ] Assemble `audit()` method calling all checkers; return `PolicyAuditResult`.
- [ ] Load SOP thresholds from `configs/pulseshift_hospital.json` in `__init__`.

**Relevant Context:**
- `policies/hospital_ops_sop.md` — source of truth for rule text; keyword list for scope check.
- `configs/pulseshift_hospital.json` — numeric thresholds.
- `core/schemas.py` — `RebalancePlan`, `PolicyAuditResult`, `PolicyViolation`.

**Status:** [ ] pending

---

### Sub-Task 6 — Confidence Gate & Audit DB (`core/confidence_gate.py`, `core/audit_db.py`)

**Intent:** Implement the governance layer. The confidence gate computes a `0.0–1.0` score from solver quality and policy outcome, then sets plan status. The audit DB logs every agent step to SQLite.

**Expected Outcomes:**
- `core/confidence_gate.py` exports `evaluate(plan, audit_result) -> ConfidenceGateResult`.
  - Score formula: starts at `1.0`; deducts per-violation penalty; deducts for QUBO objective above baseline; returns `status = "PENDING_HUMAN_APPROVAL"` if score `< 0.55` or any policy violation exists.
- `core/audit_db.py` exports `AuditDB` class with `log(entry: AuditLogEntry)` and `get_recent(n: int) -> list[AuditLogEntry]`.
  - SQLite path defaults to `audit_log.db` in project root; path is gitignored.
  - Schema auto-created on first connect.
  - Secrets are never logged — the `AuditLogEntry` schema contains no credentials fields.

**Todo List:**
- [ ] Implement confidence scoring function with documented formula and tunable weights loaded from config.
- [ ] Implement `PENDING_HUMAN_APPROVAL` trigger logic (score < 0.55 OR any policy FAIL).
- [ ] Implement `AuditDB.__init__` creating `audit_log.db` and running `CREATE TABLE IF NOT EXISTS`.
- [ ] Implement `AuditDB.log(entry)` — INSERT with all `AuditLogEntry` fields; timestamps stored as ISO-8601 strings.
- [ ] Implement `AuditDB.get_recent(n)` — SELECT last N rows ORDER BY timestamp DESC.
- [ ] Implement `AuditDB.update_decision(plan_id, decision)` — called when HITL Approve/Reject lands.
- [ ] Confirm no credentials or `.env` values are referenced in either module.

**Relevant Context:**
- `core/schemas.py` — `ConfidenceGateResult`, `AuditLogEntry`.
- `.gitignore` / `.bobignore` — `*.db` already excluded.

**Status:** [ ] pending

---

### Sub-Task 7 — ShiftCommander Supervisor Agent (`agents/shift_commander.py`)

**Intent:** Orchestrate the full pipeline — invoke solver, invoke PolicyGuard, run confidence gate, call IBM Granite for plain-language brief, log each step — and return a `CommanderBrief`. Implements the automatic local fallback when Watson credentials are absent.

**Expected Outcomes:**
- `agents/shift_commander.py` exports `ShiftCommander` class with `run(event: HospitalEvent, solver_mode: str) -> CommanderBrief`.
- Steps executed and timed (latency logged per step): (1) solve, (2) audit, (3) gate, (4) brief generation.
- Granite call uses `ibm-watsonx-ai` SDK with model `ibm/granite-3-8b-instruct`; URL and credentials loaded from env vars only (never hardcoded).
- Fallback activates when `WATSONX_API_KEY` / `WATSONX_PROJECT_ID` are absent or the SDK raises an auth/network error; fallback generates a deterministic template brief from the structured plan data, sets `llm_source = "local_fallback"`.
- Each step writes an `AuditLogEntry` via `AuditDB`.

**Todo List:**
- [ ] Implement `_load_watsonx_client()` — returns `ModelInference` or `None`; reads env vars via `python-dotenv`; never raises, returns None on any config/network error.
- [ ] Implement `_generate_brief_granite(plan, audit, gate, client) -> str` — builds a structured prompt; calls Granite; returns generated text.
- [ ] Implement `_generate_brief_local(plan, audit, gate) -> str` — deterministic f-string template summarizing plan stats, violation count, and gate status; no external calls.
- [ ] Implement `run()` orchestration method with per-step timing using `time.perf_counter`.
- [ ] Ensure every step writes to `AuditDB` with `agent="shift_commander"` or the sub-agent name.
- [ ] Surface `llm_source` in returned `CommanderBrief`.

**Relevant Context:**
- `core/solver.py`, `agents/policy_guard.py`, `core/confidence_gate.py`, `core/audit_db.py` — all consumed here.
- `core/schemas.py` — `CommanderBrief`, `AuditLogEntry`.
- `.env.example` — key names `WATSONX_API_KEY`, `WATSONX_PROJECT_ID`, `WATSONX_URL`.

**Status:** [ ] pending

---

### Sub-Task 8 — FastAPI Backend (`api/main.py`)

**Intent:** Expose the agent pipeline through four REST endpoints with strict JSON contracts and OpenAPI 3.0 metadata structured for IBM watsonx Orchestrate import.

**Expected Outcomes:**
- Four endpoints functional:
  - `POST /optimize-rebalance` — accepts `HospitalEvent`, returns `CommanderBrief`.
  - `POST /audit-policy` — accepts `RebalancePlan + HospitalEvent`, returns `PolicyAuditResult`.
  - `POST /approve-plan` — accepts `ApprovalRequest`, updates SQLite, returns updated `ConfidenceGateResult`.
  - `GET /health` — returns `{"status": "ok", "version": "0.1.0"}`.
- OpenAPI `info` block: title `PulseShift Enterprise`, version `0.1.0`, clear description.
- `servers` block: single entry `url: http://localhost:8000` — no parameters.
- All `operationId` values: `snake_case` (e.g., `optimize_rebalance`, `audit_policy`, `approve_plan`, `health_check`).
- Route handlers are thin — all logic delegated to agents/core modules.
- No secrets logged or returned in any response.

**Todo List:**
- [ ] Create `FastAPI` app instance with full `info` metadata.
- [ ] Implement `POST /optimize-rebalance` calling `ShiftCommander.run()`.
- [ ] Implement `POST /audit-policy` calling `PolicyGuard.audit()`.
- [ ] Implement `POST /approve-plan` calling `AuditDB.update_decision()` and re-evaluating gate status.
- [ ] Implement `GET /health`.
- [ ] Add `servers` override to the OpenAPI schema via `app.servers = [{"url": "http://localhost:8000"}]`.
- [ ] Add `operationId` to each route via the `operation_id` parameter of the decorator.
- [ ] Verify the auto-generated `/openapi.json` is valid OpenAPI 3.0 by inspection.

**Relevant Context:**
- `agents/shift_commander.py`, `agents/policy_guard.py`, `core/audit_db.py`, `core/confidence_gate.py`.
- `core/schemas.py` — all request/response types.
- AGENTS.md: "Keep FastAPI route handlers thin."

**Status:** [ ] pending

---

### Sub-Task 9 — Streamlit Command HUD (`ui/app.py`)

**Intent:** Build a single-page dashboard that calls the FastAPI backend over HTTP (using `httpx`), displays all results, and provides HITL Approve/Reject controls.

**Expected Outcomes:**
- Domain preset selector shows `PulseShift Hospital Ops` (sole option in this prototype).
- Three scenario buttons trigger the corresponding synthetic scenario via `POST /optimize-rebalance`.
- Results display: step-by-step agent reasoning trace, audit violations, confidence score, `llm_source` badge, solver mode selector.
- Comparison table: naive baseline violations vs. governed QUBO violations.
- SQLite audit trace table (last 20 rows via `GET /audit-recent` or direct `AuditDB` read — see note below).
- HITL panel: shown only when `gate.status == "PENDING_HUMAN_APPROVAL"`; Approve/Reject buttons call `POST /approve-plan`.
- Streamlit never imports FastAPI or agent internals directly — all data via HTTP calls to `localhost:8000`.

**Todo List:**
- [ ] Add `GET /audit-recent` endpoint in `api/main.py` returning last 20 `AuditLogEntry` rows (add to Sub-Task 8 scope or handle here as an addendum).
- [ ] Implement domain selector sidebar.
- [ ] Implement three scenario trigger buttons with `httpx.post` calls.
- [ ] Implement results panel: brief text, plan assignments table, audit violations, confidence badge.
- [ ] Implement baseline vs. governed comparison table.
- [ ] Implement audit trace expander with SQLite rows.
- [ ] Implement HITL Approve/Reject panel with conditional rendering.
- [ ] Handle backend-unreachable state gracefully (show "Start the API server first" message).

**Relevant Context:**
- AGENTS.md: "Streamlit pages must never import FastAPI internals directly."
- `api/main.py` — all data surfaces through HTTP.
- `core/schemas.py` — JSON shapes returned by API.

**Status:** [ ] pending

---

### Sub-Task 10 — Test Matrix (`tests/test_pulseshift.py`)

**Intent:** Provide a pytest suite that covers all critical paths: solver correctness, policy auditor rules, confidence gate thresholds, API contract, and the three demo scenarios end-to-end.

**Expected Outcomes:**
- All tests pass with `pytest` from project root.
- No test reads `.env` or hits real external services — Granite calls are monkeypatched.
- Tests import fixtures from `data/synthetic/scenarios.py` — no inline fixture data.

**Todo List:**
- [ ] `test_solver_classical_exact` — runs solver on `scenario_icu_surge()`, asserts `governed_violations < baseline_violations`, asserts runtime `< 10 ms`.
- [ ] `test_solver_qaoa_stub` — runs solver with `qiskit_qaoa_sim` mode, asserts same return shape as classical path.
- [ ] `test_policy_guard_pass` — audits a clean plan from `scenario_icu_surge()`, asserts `policy_status == "PASS"`.
- [ ] `test_policy_guard_fail_shift_cap` — audits a plan with `shift_hours = 13`, asserts `policy_status == "FAIL"` and violation rule name contains "shift_cap".
- [ ] `test_policy_guard_insufficient_data` — passes `scenario_out_of_scope()`, asserts `policy_status == "INSUFFICIENT_POLICY_DATA"`.
- [ ] `test_confidence_gate_approve` — evaluates a PASS audit + low-violation plan, asserts `status == "APPROVED"` and `confidence >= 0.55`.
- [ ] `test_confidence_gate_hitl` — evaluates a FAIL audit, asserts `status == "PENDING_HUMAN_APPROVAL"`.
- [ ] `test_audit_db_roundtrip` — writes an `AuditLogEntry`, reads it back, asserts fields match.
- [ ] `test_shift_commander_local_fallback` — monkeypatches `_load_watsonx_client` to return `None`, asserts `llm_source == "local_fallback"`.
- [ ] `test_api_optimize_rebalance` — uses `httpx.AsyncClient` with FastAPI `TestClient`; posts `scenario_icu_surge()`, asserts 200 and `CommanderBrief` shape.
- [ ] `test_api_approve_plan` — posts an approval for a HITL-escalated plan, asserts decision recorded.
- [ ] `test_api_health` — asserts `GET /health` returns `{"status": "ok"}`.
- [ ] `test_scenario_1_happy_path` — full pipeline for Scenario 1: asserts `gate.status == "APPROVED"`.
- [ ] `test_scenario_2_hitl_escalation` — full pipeline for Scenario 2: asserts `gate.status == "PENDING_HUMAN_APPROVAL"`.
- [ ] `test_scenario_3_refusal` — full pipeline for Scenario 3: asserts `policy_status == "INSUFFICIENT_POLICY_DATA"`.

**Relevant Context:**
- `data/synthetic/scenarios.py` — all fixture sources.
- `core/schemas.py` — expected return types.
- All agent/core modules completed in prior sub-tasks.

**Status:** [ ] pending

---

## Implementation Order

```
Sub-Task 1  →  Sub-Task 2  →  Sub-Task 3
                                  ↓
Sub-Task 4  ←─────────────────────┤
Sub-Task 5  ←─────────────────────┤
                                  ↓
Sub-Task 6  (depends on 2)
                                  ↓
Sub-Task 7  (depends on 4, 5, 6)
                                  ↓
Sub-Task 8  (depends on 7)
Sub-Task 9  (depends on 8)
Sub-Task 10 (depends on all)
```

---

## Security & Compliance Checklist

- [ ] `.env` loaded via `python-dotenv`; never read by agents or logged.
- [ ] `AuditLogEntry` schema contains no credentials fields — confirmed by schema definition.
- [ ] `audit_log.db` in `.gitignore` and `.bobignore`.
- [ ] `configs/pulseshift_hospital.json` contains only synthetic thresholds — no hospital names matching real institutions.
- [ ] All synthetic scenario data uses fictitious hospital identifiers (`Hospital-Alpha`, `Hospital-Beta`, `Hospital-Gamma`).
- [ ] `policies/hospital_ops_sop.md` contains explicit "out-of-scope" statement covering clinical diagnosis.
- [ ] `_load_watsonx_client()` swallows auth errors silently — no credentials printed to stdout/stderr.
