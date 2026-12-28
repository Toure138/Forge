import pytest

from app.api.routes import agents as routes
from tests.agents.bench import sent
from tests.api.test_rag_agent import messages_of
from tests.api.test_stopped_answers import AFTER, SECRET_QUESTION
from tests.api.test_stopped_answers import desk as desk
from tests.api.test_stopped_answers import notice as notice
from tests.api.test_stopped_runs import NEXT, Discussion, thread_of


@pytest.mark.asyncio
async def test_saved_exchange_is_marked_by_server(desk, notice, monkeypatch):
    chat = Discussion(desk, "rag", notice)
    page, save = chat.page(SECRET_QUESTION), routes._append_exchange

    async def close_after_save(*args):
        await save(*args)
        page.closed.set()
        await page.over.wait()
        raise AssertionError("Expected cancellation")

    async with chat.app.router.lifespan_context(chat.app):
        with monkeypatch.context() as patched:
            patched.setattr(routes, "_append_exchange", close_after_save)
            await page.read()
        thread = thread_of(page)
        rows = messages_of(desk.world, desk.person, thread)
        assert [row["discarded"] for row in rows] == [False, True]
        chat.more = {"thread_id": thread}
        await chat.ask(NEXT)
        assert SECRET_QUESTION not in "\n".join(
            sent(messages) for messages in chat.models.received[1:]
        )


@pytest.mark.asyncio
async def test_client_marks_stopped_id_persistently(desk, notice):
    chat = Discussion(desk, "rag", notice)
    async with chat.app.router.lifespan_context(chat.app):
        page = await chat.ask(SECRET_QUESTION)
        thread = thread_of(page)
        stopped = dict(page.events)["metadata"]["answer_id"]
        chat.more = {"thread_id": thread, "stopped_answer_ids": [stopped]}
        await chat.ask(NEXT)
        rows = messages_of(desk.world, desk.person, thread)
        assert rows[1]["discarded"]
        chat.more = {"thread_id": thread}
        await chat.ask(AFTER)
    history = "\n".join(sent(messages) for messages in chat.models.received[1:])
    assert SECRET_QUESTION not in history
