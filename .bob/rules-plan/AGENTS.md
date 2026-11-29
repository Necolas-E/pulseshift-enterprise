# AGENTS.md — Plan Mode

This file provides guidance to agents when working with code in this repository.

## Mandatory Rules (repeat — non-negotiable)

- Plans must never include steps that read, log, or expose `.env`, `secrets/`, or credential files.
- All planned features operate on synthetic hospital-ops data (beds, float nurses, equipment). No real PII. No clinical decision logic.

## Architectural Constraints

> TODO: Expand after scaffolding. Placeholders reflect intended design.

- **FastAPI + Streamlit are decoupled.** Plan UI changes and API changes as separate sub-tasks.
- **SQLite `.db` files are gitignored.** Migration strategy (Alembic or manual scripts) must be decided and documented before planning schema changes.
- **Synthetic data layer is shared** between tests and the app — changes to `data/synthetic/` affect both; plan accordingly.
- **No real patient data path** must ever be introduced, even for testing. All new data sources must be vetted as synthetic before being planned.
