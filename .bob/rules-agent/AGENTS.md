# AGENTS.md — Agent (Coding) Mode

This file provides guidance to agents when working with code in this repository.

## Mandatory Rules (repeat — non-negotiable)

- Never read, write, or log `.env`, `*.key`, `secrets/`, or any credential file.
- All data must be synthetic hospital-ops data only (beds, float nurse teams, equipment). No real PII. No clinical diagnosis generation.

## Coding Constraints

> TODO: Expand after scaffolding. Placeholders below reflect intended architecture.

- **FastAPI routers** must stay thin — delegate to service classes, not inline logic.
- **Streamlit** pages call services or the API; they must not import router modules.
- **Synthetic data** generators: add to `data/synthetic/`, import in fixtures — never inline in test bodies.
- **Database writes** (`*.db`) are always to a path resolved from env config, never hardcoded.
- Tests live alongside source (`pytest` path-based discovery) — confirm layout after scaffolding.
