"""The beginning of the messages kept by Anthropic (spec 038, FR-11; plan P7): what is sent, what is
set aside, what is counted. On a fake server: no network."""

import copy
import json
from typing import Any

import pytest
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from app.core.llm import MeteredModel, bounded, input_bytes, reserved_micros, spent_micros
from app.core.llm.cache import marked
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels
from tests.fakes.provider_server import FakeProviderServer
from tests.fakes.spending import FakeAccount
from tests.llm.test_metered import CLAUDE_EVENTS, SSE, real, search

CACHED = TEST_CATALOG.cached()
CLAUDE = bounded(CACHED.require("anthropic:claude-opus-5-5"), 16_000)
GEMINI = CACHED.require("google_genai:gemini-test")
MARK = {"type": "ephemeral"}
RULES = SystemMessage("Des règles.")
ASKED = HumanMessage("Quel est le préavis ?")
TALK: list[BaseMessage] = [RULES, ASKED, AIMessage("Trois mois."), HumanMessage("Et ensuite ?")]
CALL = AIMessage("", tool_calls=[{"name": "search", "args": {"question": "x"}, "id": "t1"}])


def _body(**cache: int) -> str:
    """Anthropic tells the whole usage twice: at the start, then at the end."""
    events: list[dict[str, Any]] = copy.deepcopy(list(CLAUDE_EVENTS))
    for usage in (events[0]["message"]["usage"], events[4]["usage"]):
        usage |= cache
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


@pytest.mark.parametrize("mode", ["ainvoke", "astream"])
async def test_what_is_kept_and_read_again_has_its_own_price(mode: str) -> None:
    """1 000 tokens at the full price, 2 000 kept (1.25 times), 40 000 read again (0.05 times)."""
    account = FakeAccount()
    body = _body(cache_creation_input_tokens=2_000, cache_read_input_tokens=40_000)
    with FakeProviderServer(200, body, content_type=SSE) as server:
        model = MeteredModel(real(CLAUDE, server), CLAUDE, account).bind_tools([search])
        if mode == "ainvoke":
            await model.ainvoke(TALK)
        else:
            assert [chunk async for chunk in model.astream(TALK)]
        (request,) = server.requests
    assert account.settled == [(1_000 + 2_500 + 2_000) * 4 + 329 * 20]
    sent = request.json
    assert sent is not None
    assert sent["system"] == [{"type": "text", "text": "Des règles.", "cache_control": MARK}]
    assert sent["messages"][-1]["content"] == [
        {"type": "text", "text": "Et ensuite ?", "cache_control": MARK}
    ]
    assert json.dumps(sent).count("cache_control") == 2


def test_only_the_end_of_the_rules_and_of_a_conversation_are_marked() -> None:
    alone = marked([RULES, ASKED])
    assert alone[1] == ASKED and alone[0].content != RULES.content
    assert RULES.content == "Des règles." and TALK[-1].content == "Et ensuite ?"  # copies
    *_, result = marked([RULES, ASKED, CALL, ToolMessage("Trouvé", tool_call_id="t1")])
    assert result.content == [{"type": "text", "text": "Trouvé", "cache_control": MARK}]
    assert marked([RULES, ASKED, CALL])[-1] == CALL  # nothing to mark in it


async def test_nothing_changes_for_a_model_without_a_known_price_of_the_cache() -> None:
    """Google does it alone: neither a mark, nor another price, even when it says what it kept."""
    assert not GEMINI.cached and not TEST_CATALOG.require(CLAUDE.id).cached
    models = FakeModels(default=["Trois mois."], usage=(1_000, 50))
    entry = bounded(GEMINI, 16_000)
    await MeteredModel(models(entry), entry, FakeAccount()).ainvoke(TALK)
    assert models.received == [TALK]
    usage = {"input_tokens": 1_000, "output_tokens": 0, "input_token_details": {"cache_read": 900}}
    assert spent_micros(entry, usage) == 1_000


def test_the_reservation_covers_a_beginning_kept_for_the_first_time() -> None:
    size = input_bytes(TALK)
    usage = {
        "input_tokens": size,
        "output_tokens": 16_000,
        "input_token_details": {"cache_creation": size},
    }
    spent = spent_micros(CLAUDE, usage)
    assert spent == size * 5 + 16_000 * 20
    assert spent <= reserved_micros(CLAUDE, size)
    plain = TEST_CATALOG.require(CLAUDE.id)
    assert reserved_micros(bounded(plain, 16_000), size) < reserved_micros(CLAUDE, size)


def test_parts_that_do_not_agree_with_the_whole_cost_the_full_price() -> None:
    usage = {"input_tokens": 10, "output_tokens": 0, "input_token_details": {"cache_read": 11}}
    assert spent_micros(CLAUDE, usage) == 40
