"""Checkpointer of the `assistant` conversations (spec 004, T052; FR-61; plan P17, R13; ADR-0005).

`conversation_checkpointer(settings, organization_id, user_id)` gives ONE run its own
`AsyncPostgresSaver`, on a connection dedicated to that run:

- opened as `forge_app` (the API's `DATABASE_URL`), OUTSIDE the engine's pool, with what the saver
  expects (`autocommit=True`, `prepare_threshold=0`, `row_factory=dict_row`);
- its RLS context set for the whole connection (`set_config(…, false)`): the organization and the
  user of the run. The checkpoint tables (migration 0005) have the « organization and owner »
  policy on columns generated from the thread key `org/user/conversation`: the saver can read and
  write the checkpoints of that user in that organization, and nothing else;
- closed when the run ends, whatever the end (answer, error, cancellation: the close is shielded
  from the cancellation).

This is the documented exception to « never a session-level setting » (R13): the connection is
never given back to a pool, so its context dies with it. The saver's tables are created by our
migration, never by `setup()` (forge_app may not create anything).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import anyio
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from sqlalchemy.engine import make_url

from app.core.config import Settings

_SET_CONTEXT = (
    "SELECT set_config('app.organization_id', %(organization_id)s, false),"
    " set_config('app.user_id', %(user_id)s, false)"
)


def libpq_url(settings: Settings) -> str:
    """`DATABASE_URL` (`postgresql+psycopg://…`, SQLAlchemy's form) as psycopg reads it."""
    url = make_url(settings.require_database_url()).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


async def _connect(settings: Settings) -> AsyncConnection[DictRow]:
    return await AsyncConnection.connect(
        libpq_url(settings), autocommit=True, prepare_threshold=0, row_factory=dict_row
    )


@asynccontextmanager
async def conversation_checkpointer(
    settings: Settings, organization_id: UUID, user_id: UUID
) -> AsyncIterator[AsyncPostgresSaver]:
    """The checkpointer of one run of `user_id` in `organization_id` (module docstring)."""
    connection = await _connect(settings)
    try:
        await connection.execute(
            _SET_CONTEXT, {"organization_id": str(organization_id), "user_id": str(user_id)}
        )
        yield AsyncPostgresSaver(connection)
    finally:
        with anyio.CancelScope(shield=True):
            await connection.close()
