"""A deleted conversation cannot be revived by an active agent run (spec 014, T015)."""

import asyncio
import threading
from datetime import timedelta

import pytest
from langchain_core.messages import AIMessage

from app.agents.blocks import limits
from tests.api.analyst import CLAUDE, GEMINI, Page, Worker, allow, choose_all, data_of
from tests.api.test_analyst_runs import Blocked, approval_page
from tests.api.test_conversation_deletion import _rows
from tests.api.test_conversations import act_as, add_conversation, conversations_of
from tests.api.test_model_usage_log import WAIT_SECONDS, HangingModel
from tests.conftest import client_for, create_test_app
from tests.db.conftest import DEFAULT_MODEL_ID
from tests.factories import World
from tests.fakes.models import FakeModels


@pytest.fixture
def analyst_desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    allow(kb_world, GEMINI, CLAUDE)
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    return kb_world


def test_delete_while_invoke_is_answering(world: World) -> None:
    model = HangingModel(
        model_id=DEFAULT_MODEL_ID,
        messages=iter([AIMessage(content="Late answer")]),
        entered=threading.Event(),
        release=threading.Event(),
    )
    app = create_test_app(
        world.clock,
        world.fake_google,
        models=lambda _entry: model,  # type: ignore[arg-type]
    )
    thread_id = add_conversation(world, world.acme, world.carole, "assistant")
    other_tab = world.client_as(world.carole, world.acme)
    replies = []
    with client_for(app) as client:
        act_as(client, world.carole, world.acme)
        task = threading.Thread(
            target=lambda: replies.append(
                client.post(
                    "/api/agents/assistant/invoke",
                    json={"message": "Wait for the answer", "thread_id": str(thread_id)},
                )
            )
        )
        task.start()
        try:
            assert model.entered.wait(timeout=WAIT_SECONDS)
            assert other_tab.delete(f"/api/conversations/{thread_id}").status_code == 204
        finally:
            model.release.set()
            task.join(timeout=WAIT_SECONDS)

    assert not task.is_alive()
    assert replies[0].status_code == 404
    assert replies[0].json()["code"] == "conversation_deleted"
    assert str(thread_id) not in str(_rows(world))
    runs = [entry for entry in world.audit(world.acme) if entry["action"] == "agent.run"]
    assert runs[-1]["details"]["result"] == "stopped"
    assert runs[-1]["details"]["reason"] == "conversation_deleted"


@pytest.mark.parametrize("with_tool", [False, True])
async def test_delete_while_assistant_model_is_answering(world: World, with_tool: bool) -> None:
    reply = (
        AIMessage(
            content="",
            tool_calls=[{"name": "get_current_time", "args": {}, "id": "call_1"}],
        )
        if with_tool
        else AIMessage(content="Late answer")
    )
    model = HangingModel(
        model_id=DEFAULT_MODEL_ID,
        messages=iter([reply, AIMessage(content="This second call must not happen")]),
        entered=threading.Event(),
        release=threading.Event(),
    )
    app = create_test_app(
        world.clock,
        world.fake_google,
        models=lambda _entry: model,  # type: ignore[arg-type]
    )
    thread_id = add_conversation(world, world.acme, world.carole, "assistant")
    page = Page(
        app,
        world,
        "/api/agents/assistant/stream",
        {"message": "Wait for the answer", "thread_id": str(thread_id)},
    )
    other_tab = world.client_as(world.carole, world.acme)
    async with app.router.lifespan_context(app):
        task = asyncio.create_task(page.read())
        try:
            assert await asyncio.to_thread(model.entered.wait, WAIT_SECONDS), page.text
            deleted = await asyncio.to_thread(other_tab.delete, f"/api/conversations/{thread_id}")
            assert deleted.status_code == 204
        finally:
            model.release.set()
        await task

    assert data_of(page.events, "error")["code"] == "conversation_deleted"
    assert "event: final" not in page.text
    assert len(model._calls) == 1
    assert str(thread_id) not in str(_rows(world))
    assert (
        other_tab.post(
            "/api/agents/assistant/invoke",
            json={"message": "Another tab", "thread_id": str(thread_id)},
        ).status_code
        == 404
    )
    runs = [entry for entry in world.audit(world.acme) if entry["action"] == "agent.run"]
    assert runs[-1]["details"]["result"] == "stopped"
    assert runs[-1]["details"]["reason"] == "conversation_deleted"
    assert runs[-1]["details"]["cost_micros"] > 0


async def test_delete_while_rag_model_is_answering(kb_world: World) -> None:
    world = kb_world
    world.indexed_document(world.contrats, ["A passage in the indexed contract."])
    model = HangingModel(
        model_id=DEFAULT_MODEL_ID,
        messages=iter([AIMessage(content="Late answer")]),
        entered=threading.Event(),
        release=threading.Event(),
    )
    app = create_test_app(
        world.clock,
        world.fake_google,
        models=lambda _entry: model,  # type: ignore[arg-type]
    )
    page = Page(
        app,
        world,
        "/api/agents/rag/stream",
        {
            "message": "Summarize the contract",
            "knowledge_base_ids": [str(world.contrats.id)],
        },
    )
    other_tab = world.client_as(world.carole, world.acme)
    async with app.router.lifespan_context(app):
        task = asyncio.create_task(page.read())
        try:
            assert await asyncio.to_thread(model.entered.wait, WAIT_SECONDS), page.text
            thread_id = data_of(page.events, "metadata")["thread_id"]
            deleted = await asyncio.to_thread(other_tab.delete, f"/api/conversations/{thread_id}")
            assert deleted.status_code == 204
        finally:
            model.release.set()
        await task

    assert data_of(page.events, "error")["code"] == "conversation_deleted"
    assert "event: final" not in page.text
    assert len(model._calls) == 1
    assert str(thread_id) not in str(_rows(world))
    runs = [entry for entry in world.audit(world.acme) if entry["action"] == "agent.run"]
    assert runs[-1]["details"]["result"] == "stopped"
    assert runs[-1]["details"]["reason"] == "conversation_deleted"
    assert runs[-1]["details"]["cost_micros"] > 0


async def test_delete_during_analyst_preparation(analyst_desk: World) -> None:
    world = analyst_desk
    world.indexed_document(world.contrats, ["A passage in the indexed contract."])
    blocked = Blocked(choose_all)
    models = FakeModels(default=Worker(select=blocked), usage=(1_000, 100))
    app = create_test_app(world.clock, world.fake_google, models=models, embedder=world.embedder)
    page = Page(
        app,
        world,
        "/api/agents/analyst/stream",
        {
            "message": "Summarize the contract",
            "knowledge_base_ids": [str(world.contrats.id)],
        },
    )
    other_tab = world.client_as(world.carole, world.acme)
    async with app.router.lifespan_context(app):
        task = asyncio.create_task(page.read())
        try:
            await blocked.reached()
            thread_id = data_of(page.events, "metadata")["thread_id"]
            deleted = await asyncio.to_thread(other_tab.delete, f"/api/conversations/{thread_id}")
            assert deleted.status_code == 204
        finally:
            blocked.release.set()
        await task

    assert data_of(page.events, "error")["code"] == "conversation_deleted"
    assert "event: plan" not in page.text
    assert len(models.calls) == 2
    assert str(thread_id) not in str(_rows(world))
    runs = [entry for entry in world.audit(world.acme) if entry["action"] == "agent.run"]
    assert runs[-1]["details"]["result"] == "stopped"
    assert runs[-1]["details"]["reason"] == "conversation_deleted"
    assert runs[-1]["details"]["cost_micros"] > 0


async def test_delete_during_analyst_analysis(analyst_desk: World) -> None:
    world = analyst_desk
    world.indexed_document(world.contrats, ["A passage in the indexed contract."])
    worker = Worker()
    blocked = worker.steps["read"] = Blocked(worker.steps["read"])
    models = FakeModels(default=worker, usage=(1_000, 100))
    app = create_test_app(world.clock, world.fake_google, models=models, embedder=world.embedder)
    other_tab = world.client_as(world.carole, world.acme)
    async with app.router.lifespan_context(app):
        _, page = await approval_page(app, world)
        thread_id = conversations_of(world, world.acme, world.carole)[0]["id"]
        task = asyncio.create_task(page.read())
        try:
            await blocked.reached()
            deleted = await asyncio.to_thread(other_tab.delete, f"/api/conversations/{thread_id}")
            assert deleted.status_code == 204
        finally:
            blocked.release.set()
        await task

    assert data_of(page.events, "error")["code"] == "conversation_deleted"
    assert "event: final" not in page.text
    assert len(models.calls) == 3
    assert str(thread_id) not in str(_rows(world))
    runs = [entry for entry in world.audit(world.acme) if entry["action"] == "agent.run"]
    assert runs[-1]["details"]["result"] == "stopped"
    assert runs[-1]["details"]["reason"] == "conversation_deleted"
    assert runs[-1]["details"]["cost_micros"] > 0
