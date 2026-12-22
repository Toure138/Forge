"""RAG evaluations (spec 005): a tool outside the platform (ADR-0006).

Launched by `uv run python -m tests.evaluations <command>`, it measures the RAG chain of spec 004
on a versioned dataset: retrieval, answers, citations, leaks and injections. It adds no route, no
table, no screen and no production dependency to the platform, and nothing in `app/`,
`migrations/` or `frontend/src/` imports it (`test_surface.py`). Level 1 (fake models, no network)
runs in `pytest`; levels 2 and 3 (real local models, real chat models) are never tests and need the
user's agreement for each campaign. Summaries hold no text and are versioned in `reports/`; details
stay in `data/evaluations/`, ignored by git.
"""
