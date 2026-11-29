# PulseShift Enterprise

> **IBM SkillsBuild AI Experiential Learning Lab — Healthcare Track**  
> Neuro-symbolic multi-agent AI for hospital operational logistics.  
> 100% synthetic data · Zero real patient PII · Zero clinical diagnosis.

---

## Overview

PulseShift Enterprise demonstrates how neuro-symbolic AI and hybrid quantum-ready
optimization can govern real-time hospital operations:

| Component | Description |
|---|---|
| **ShiftCommander** | Supervisor agent — orchestrates solve → audit → gate → brief |
| **PolicyGuard** | Collaborator agent — audits plans against 4 SOP rules |
| **QUBO Solver** | Binary optimization for float-nurse & equipment reallocation |
| **Confidence Gate** | Numeric score (0–1); escalates to HITL if < 0.55 or policy FAIL |
| **Audit DB** | SQLite trace of every agent step (no credentials ever logged) |
| **FastAPI** | OpenAPI 3.0 backend importable by IBM watsonx Orchestrate |
| **Streamlit HUD** | Command dashboard with HITL Approve/Reject controls |

---

## Quickstart

### 1. Create virtual environment & install dependencies

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure credentials (optional)

```bash
cp env.example .env
# Edit .env and fill in WATSONX_API_KEY, WATSONX_PROJECT_ID
# Leave blank to run in local-fallback mode (no IBM cloud needed)
```

### 3. Run the FastAPI backend

```bash
uvicorn api.main:app --reload
# → http://localhost:8000
# → http://localhost:8000/docs  (Swagger UI)
# → http://localhost:8000/openapi.json  (watsonx Orchestrate import)
```

### 4. Run the Streamlit dashboard (new terminal)

```bash
streamlit run ui/app.py
# → http://localhost:8501
```

### 5. Run all tests

```bash
pytest -v
```

---

## Demo Scenarios

| # | Scenario | Expected Outcome |
|---|---|---|
| 1 | Sudden ICU Surge & Nurse Callout | ✅ APPROVED — QUBO plan within SOP bounds |
| 2 | Overtime Breach / Telemetry Conflict | ⚠️ PENDING_HUMAN_APPROVAL — confidence < 0.55 |
| 3 | Clinical Diagnosis Query | 🚫 INSUFFICIENT_POLICY_DATA — refused |

---

## Architecture

```
HospitalEvent
     │
     ▼
ShiftCommander (agents/shift_commander.py)
  ├─ 1. QUBO Solver        (core/solver.py)
  ├─ 2. PolicyGuard        (agents/policy_guard.py)
  ├─ 3. Confidence Gate    (core/confidence_gate.py)
  └─ 4. Brief Generator    (Granite via ibm-watsonx-ai / local fallback)
                │
                ▼
         CommanderBrief ──► FastAPI (api/main.py) ──► Streamlit HUD (ui/app.py)
                                     │
                              SQLite AuditDB (core/audit_db.py)
```

---

## Solver Modes

| Mode | Description |
|---|---|
| `classical_exact` | Exhaustive binary enumeration over QUBO matrix — `< 10 ms` |
| `qiskit_qaoa_sim` | Future stub — returns classical result with warning |

---

## SOP Rules (from `policies/hospital_ops_sop.md`)

1. **Shift Cap** — Max 12-hour nurse shift.
2. **ICU Credential Match** — ICU requires `critical_care_rn` or `icu_certified_rn`.
3. **ICU Nurse Ratio** — Min 1:2 nurse-to-bed ratio post-reallocation.
4. **Equipment Reserve** — No hospital may drop below 15% ventilator/ECMO buffer.

---

## Project Structure

```
pulseshift-enterprise/
├── configs/pulseshift_hospital.json   # Domain rules & thresholds
├── policies/hospital_ops_sop.md       # SOP rules
├── core/
│   ├── schemas.py                     # Pydantic v2 models
│   ├── solver.py                      # Hybrid QUBO solver
│   ├── confidence_gate.py             # Governance gate
│   └── audit_db.py                    # SQLite logger
├── agents/
│   ├── shift_commander.py             # Supervisor agent
│   └── policy_guard.py                # Policy auditor
├── api/main.py                        # FastAPI backend
├── ui/app.py                          # Streamlit dashboard
├── data/synthetic/scenarios.py        # Demo fixtures
├── tests/test_pulseshift.py           # pytest suite
└── requirements.txt
```

---

## Security & Compliance

- **Zero secrets** in source code or logs — credentials loaded from `.env` only.
- `.env`, `audit_log.db` are gitignored and bob-ignored.
- All hospital identifiers are synthetic: `Hospital-Alpha`, `Hospital-Beta`, `Hospital-Gamma`.
- No real patient PII anywhere in the codebase.
- Clinical diagnosis queries are explicitly refused (`INSUFFICIENT_POLICY_DATA`).

---

## IBM watsonx Orchestrate Import

1. Start the FastAPI server (`uvicorn api.main:app --reload`).
2. Navigate to `http://localhost:8000/openapi.json`.
3. Import the JSON into watsonx Orchestrate as a custom skill.
4. The `servers` block is pre-set to `http://localhost:8000`.

---

*PulseShift Enterprise — IBM SkillsBuild AI Experiential Learning Lab prototype.*  
*Synthetic data only. Not for clinical use.*
