# AGENTS.md — Ask Mode

This file provides guidance to agents when working with code in this repository.

## Mandatory Rules (repeat — non-negotiable)

- Never surface, print, or reference `.env`, `secrets/`, `*.key`, or credential values.
- Domain is synthetic hospital **operations** only: bed management, float nurse scheduling, equipment logistics. Not clinical.

## Documentation Context

> TODO: Expand after scaffolding.

- FastAPI docs auto-generated at `/docs` (Swagger) and `/redoc` — these are the canonical API reference.
- Streamlit UI is the ops dashboard; it is separate from the API layer.
- Synthetic data schema is the source of truth for domain terminology — check `data/synthetic/` before answering domain questions.
