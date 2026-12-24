"""Event loop helpers, and what must be written even if a request is cancelled (`whatever_happens`).

psycopg's async API does not support Windows' default ``ProactorEventLoop``: it needs a
``SelectorEventLoop``. Use ``selector_loop_factory`` wherever a loop is created, e.g.
``uvicorn app.main:app --loop app.core.aio:selector_loop_factory``.
"""

import asyncio
from collections.abc import Coroutine
from typing import Any

import anyio

UVICORN_LOOP_OPTION = "--loop app.core.aio:selector_loop_factory"


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    """Return a new ``SelectorEventLoop`` (psycopg async rejects the Windows Proactor loop).

    Takes no argument: uvicorn calls the object imported by ``--loop module:callable`` as is.
    """
    return asyncio.SelectorEventLoop()


async def whatever_happens(work: Coroutine[Any, Any, None]) -> None:
    """Run `work` to its end even if the caller is cancelled, then let the cancellation go on.

    A shield of anyio alone is not enough: `ainvoke` of LangChain runs each call in a task of its
    own, which receives the cancellation of the request again and again, and a server that stops
    cancels the tasks of asyncio directly. Hence the separate task."""
    task = asyncio.ensure_future(work)
    cancelled: asyncio.CancelledError | None = None
    with anyio.CancelScope(shield=True):
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError as error:
                cancelled = error
    if cancelled is not None:
        raise cancelled
    task.result()


def ensure_selector_event_loop() -> None:
    """Refuse to start on a Proactor loop, with the fix, instead of failing at the first query."""
    proactor = getattr(asyncio, "ProactorEventLoop", None)  # exists on Windows only
    if proactor is not None and isinstance(asyncio.get_running_loop(), proactor):
        raise RuntimeError(
            "The running event loop is a ProactorEventLoop, which psycopg's async API cannot use. "
            f"Start the server with: uv run uvicorn app.main:app {UVICORN_LOOP_OPTION} "
            "(tests: TestClient(..., backend_options={'loop_factory': asyncio.SelectorEventLoop}))."
        )
