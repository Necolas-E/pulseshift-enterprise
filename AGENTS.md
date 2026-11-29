# AGENTS.md

This file provides guidance to agents when working with code in this repository.

---

## ⚠️ Mandatory Workspace Rules

1. **Never** read, print, log, display, or commit `.env`, `.env.*`, `*.key`, `*.pem`, `secrets/`, `config/credentials.json`, or any API credentials. Treat all secrets as write-once by humans, never touched by agents.
2. **Synthetic data only.** This project uses 100% synthetic hospital operations data (beds, float nurse teams, equipment logistics). Never introduce real patient PII. Never generate autonomous clinical diagnoses or treatment decisions.
3. All synthetic data generators live in `data/synthetic/` — never inline fixture data in tests or source files.
4. `audit_log.db` is gitignored and bob-ignored — never read or reference its contents in code output.

---

## Stack

- **Language:** Python 3.11+ (`.venv` virtualenv, `__pycache__` standard)
- **API layer:** FastAPI + Uvicorn
- **UI layer:** Streamlit
- **Testing:** pytest (`.pytest_cache/` present)
- **Database:** SQLite (`audit_log.db`, gitignored)
- **Optimization:** NumPy / SciPy QUBO (classical exact); Qiskit QAOA (future stub)
- **LLM:** ibm-watsonx-ai → `ibm/granite-3-8b-instruct`; local fallback when credentials absent

---

## Commands

```bash
# Create virtual environment and install dependencies
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run FastAPI dev server (backend)
uvicorn api.main:app --reload
# API docs: http://localhost:8000/docs
# OpenAPI JSON: http://localhost:8000/openapi.json

# Run Streamlit Command HUD (frontend, new terminal)
streamlit run ui/app.py
# Dashboard: http://localhost:8501

# Run all tests
pytest -v

# Run a single test file
pytest tests/test_pulseshift.py -v

# Run a single test by name
pytest tests/test_pulseshift.py::test_scenario_1_happy_path -v

# Lint / format check
ruff check .
ruff format --check .

# Fix lint issues automatically
ruff check --fix .
ruff format .
```

---

## Project Structure

```
pulseshift-enterprise/
├── configs/
│   └── pulseshift_hospital.json   # Domain rules, unit capacities, SOP thresholds
├── policies/
│   └── hospital_ops_sop.md        # Four SOP rules + out-of-scope declaration
├── core/
│   ├── schemas.py                 # All Pydantic v2 request/response models
│   ├── solver.py                  # Hybrid QUBO solver (classical_exact + QAOA stub)
│   ├── confidence_gate.py         # Confidence scoring + HITL trigger
│   └── audit_db.py                # SQLite audit logger
├── agents/
│   ├── shift_commander.py         # Supervisor agent: orchestrates full pipeline
│   └── policy_guard.py            # Collaborator agent: SOP auditor
├── api/
│   └── main.py                    # FastAPI: 5 endpoints + OpenAPI 3.0 metadata
├── ui/
│   └── app.py                     # Streamlit Command HUD (calls API via httpx)
├── data/
│   └── synthetic/
│       └── scenarios.py           # Three deterministic demo scenario fixtures
├── tests/
│   └── test_pulseshift.py         # pytest: 20+ tests covering all critical paths
├── requirements.txt
├── pyproject.toml                 # ruff config, pytest config
├── env.example                    # Credentials template (copy to .env)
└── README.md
```

---

## Code Style

- Keep FastAPI route handlers thin — all business logic belongs in `agents/` or `core/`.
- Streamlit pages (`ui/`) must never import FastAPI internals or agent/core modules directly — all data flows through HTTP calls to `localhost:8000`.
- All synthetic data generators live in `data/synthetic/` — not inlined in tests.
- Pydantic v2 models use `model_config = ConfigDict(str_strip_whitespace=True)`.
- `str` enums for all status/decision/source types so they serialize cleanly to JSON.
- Per-module docstrings explain purpose and security constraints at the top.

---

## Security Reminders (enforced by `.bobignore`)

The following are gitignored **and** bob-ignored — never reference their contents in code or output:

```
.env  .env.*  secrets/  *.key  *.pem  config/credentials.json  *.db  __pycache__/  .venv/
```

The `_load_watsonx_client()` function in `agents/shift_commander.py` swallows all auth/network
errors silently — credentials are never printed to stdout, stderr, or any log.

---

## Demo Scenarios

| # | Scenario | Trigger | Expected Result |
|---|---|---|---|
| 1 | ICU Surge & Nurse Callout | `scenario_icu_surge()` | APPROVED, confidence ≥ 0.55 |
| 2 | Overtime Breach / HITL Escalation | `scenario_overtime_breach()` | PENDING_HUMAN_APPROVAL |
| 3 | Clinical Diagnosis Query | `scenario_out_of_scope()` | INSUFFICIENT_POLICY_DATA |
