"""Async engine of the API (role `forge_app`, subject to RLS).

Created in the application's lifespan and disposed on shutdown (`app/main.py`).

At DEBUG, SQLAlchemy logs the rows of every result (« Row (…) »): passages' texts, documents'
names, questions stored. `hide_parameters` hides the bound values only; `NoResultRows` drops these
records from the engine's logger (spec 004, FR-66; spec 007, FR-24, AC-23). The statements,
without their values, are still logged at INFO.
"""

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.config import Settings

ENGINE_LOGGER: str = "sqlalchemy.engine.Engine"


class NoResultRows(logging.Filter):
    """Keeps the records of SQLAlchemy's engine from INFO up: below, they carry result rows."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.INFO


def _drop_result_rows() -> None:
    engine_logger = logging.getLogger(ENGINE_LOGGER)
    if not any(isinstance(f, NoResultRows) for f in engine_logger.filters):
        engine_logger.addFilter(NoResultRows())


def create_engine(settings: Settings, **options: Any) -> AsyncEngine:
    """Engine on `DATABASE_URL` (clear error if missing). Connects lazily, on first use.

    `hide_parameters=True`: if SQL logging is switched on, statements are logged without their
    bound values, which include login `state` / `nonce` / PKCE verifier and CSRF tokens (FR-41).
    Error messages lose the values too. The result rows are never logged (`NoResultRows`)."""
    _drop_result_rows()
    return create_async_engine(
        settings.require_database_url(), **({"hide_parameters": True} | options)
    )
