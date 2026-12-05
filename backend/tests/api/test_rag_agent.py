"""The RAG agent through the agent routes (spec 004, phase 9).

T047: starting a RAG conversation (`POST /api/agents/rag/invoke`, FR-46, FR-51, FR-54, FR-58).
The route checks, in this order, before any model is built or called and before any conversation
exists: agent known -> question (1 to 2 000 characters once stripped, the bound of the direct
search, 422 of validation) -> bases (1 to `RAG_MAX_KNOWLEDGE_BASES` distinct ones, 422
`knowledge_bases_required`) -> each base readable (the first one that is not refuses the whole
request with its own answer) -> their levels -> the organization's rules -> `decide(…,
confidential)` -> refusal journaled (`agent.run`) OR the question turned into a vector by the
injected embedder (503 `embedding_model_unavailable`, journaled like the refusals) -> the
conversation and its bases created -> the graph built and run, inside the error handling.

`assistant` has no access to the knowledge bases (FR-51, AC-61): bases sent to it are refused.

Until T049 and T050, continuing a RAG conversation and streaming a RAG run are refused with 501
(`not_implemented`), before any conversation is created and any model is called: a conversation is
never created to fail afterwards.

Fixture `kb_world`: « Contrats » (Acme, standard: Carole owner, Eve reader), « RH » (Acme,
confidential: Alice owner), « Ventes » (Globex: Gina owner). Acme allows the platform default,
Claude Opus 5.5, only (no model permitted for confidential bases).
"""

import uuid
from collections.abc import Sequence
from typing import Any, get_args

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from psycopg.rows import dict_row

from app.agents.assistant.tools import TOOLS
from app.agents.rag.graph import Outcome
from app.agents.registry import AGENTS
from app.db.tables import RAG_OUTCOME_VALUES
from app.schemas.agents import RagOutcome
from tests.api.test_conversations import PoolProbeModel, act_as, conversations_of, sse_events
from tests.api.test_search import SpyEmbedder
from tests.conftest import client_for, create_test_app
from tests.db.conftest import DEFAULT_MODEL_ID, set_context
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels

CLAUDE = DEFAULT_MODEL_ID
OPENAI = "openai:gpt-test"
CLAUDE_REF = {"id": CLAUDE, "display_name": "Claude Opus 5.5", "provider": "anthropic"}
MODES = ("invoke", "stream")
QUESTION = "Quel est le délai de préavis ?"
PASSAGE = "Le préavis est de trois mois."

KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
KNOWLEDGE_BASES_REQUIRED = {
    "code": "knowledge_bases_required",
    "message": "This agent needs 1 to 10 distinct knowledge bases.",
}
KNOWLEDGE_BASES_NOT_SUPPORTED = {
    "code": "knowledge_bases_not_supported",
    "message": "This agent does not use knowledge bases.",
}
EMBEDDING_UNAVAILABLE = {
    "code": "embedding_model_unavailable",
    "message": "The embedding model is unavailable. Try again later.",
}
MODEL_NOT_ALLOWED = {
    "code": "model_not_allowed",
    "message": "This model is not allowed for this agent in your organization.",
}


def ids_of(bases: Sequence[KnowledgeBase | uuid.UUID]) -> list[str]:
    return [str(kb.id if isinstance(kb, KnowledgeBase) else kb) for kb in bases]


def rag_run(
    client: TestClient,
    bases: Sequence[KnowledgeBase | uuid.UUID] | None,
    message: str = QUESTION,
    *,
    mode: str = "invoke",
    model_id: str | None = None,
    agent: str = "rag",
    **extra: Any,
) -> httpx.Response:
    """`POST /api/agents/{agent}/{mode}`, with `knowledge_base_ids` when `bases` is not None."""
    body: dict[str, Any] = {"message": message, **extra}
    if bases is not None:
        body["knowledge_base_ids"] = ids_of(bases)
    if model_id is not None:
        body["model_id"] = model_id
    return client.post(f"/api/agents/{agent}/{mode}", json=body)


def assert_refused_before_anything(
    response: httpx.Response, status: int, expected: dict[str, Any], models: FakeModels
) -> None:
    """A JSON refusal (never an opened stream), with no model built or called."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/json"
    assert "event:" not in response.text
    assert response.json() == expected
    assert models.calls == [] and models.built == []


def conversation_bases(world: World, person: Person, conversation_id: str) -> set[uuid.UUID]:
    """The bases recorded for one of `person`'s conversations in Acme, read as `forge_app` under
    their context (RLS)."""
    set_context(world.conn, org=world.acme, user=person.id)
    with world.conn.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(
            "SELECT knowledge_base_id, organization_id, user_id FROM conversation_knowledge_bases"
            " WHERE conversation_id = %s",
            (conversation_id,),
        ).fetchall()
    world.conn.commit()
    assert {(row["organization_id"], row["user_id"]) for row in rows} <= {(world.acme, person.id)}
    return {row["knowledge_base_id"] for row in rows}


def last_run_entry(world: World) -> dict[str, Any]:
    entries = [e for e in world.audit(world.acme) if e["action"] == "agent.run"]
    assert entries, "no agent.run entry"
    return entries[-1]


def cited(document_chunk: uuid.UUID, text: str = PASSAGE) -> str:
    """A model answer citing a passage by its short id (`citations.short_id`)."""
    return f"{text.removesuffix('.')} [{document_chunk.hex[:8]}]."


# --- T047: starting a RAG conversation ---


BASE_CASES = ["unreadable", "none", "too_many"]


@pytest.mark.parametrize("case", BASE_CASES)
def test_start_on_unreadable_or_invalid_bases_refused(kb_world: World, case: str) -> None:
    """AC-55 (FR-46): Carole, not a member of « RH », asks for a RAG conversation on it: the
    answer of a base that does not exist; without any base (field absent or empty) or with more
    than the limit: refused as invalid (422 `knowledge_bases_required`). Each time, in both modes:
    a JSON refusal, no model built or called, no question embedded, no conversation created."""
    world = kb_world
    models = FakeModels(default=["Jamais"])
    embedder = SpyEmbedder()
    carole = world.client_as(world.carole, world.acme, models=models, embedder=embedder)
    eleven = [world.contrats.id, *(uuid.uuid4() for _ in range(10))]
    attempts: dict[str, list[tuple[Sequence[KnowledgeBase | uuid.UUID] | None, int, Any]]] = {
        "unreadable": [([world.rh], 404, KB_NOT_FOUND)],
        "none": [(None, 422, KNOWLEDGE_BASES_REQUIRED), ([], 422, KNOWLEDGE_BASES_REQUIRED)],
        "too_many": [(eleven, 422, KNOWLEDGE_BASES_REQUIRED)],
    }

    for bases, status, expected in attempts[case]:
        for mode in MODES:
            response = rag_run(carole, bases, "Mon secret 4242", mode=mode)

            assert_refused_before_anything(response, status, expected, models)
    assert embedder.queries == []
    assert conversations_of(world, world.acme, world.carole) == []
    assert "4242" not in str(world.audit(world.acme))


def test_start_creates_conversation_with_its_bases(kb_world: World) -> None:
    """FR-46, FR-54: Eve starts a RAG conversation on « Contrats » and « Projets » (both
    readable, standard): the question is embedded by the application's embedder, the model of the
    organization (Claude) answers once from the passage found, the answer comes back verified,
    and the conversation exists, with its model and exactly its two bases. Its run is in the
    usage log."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.eve: "owner"})
    document = world.indexed_document(world.contrats, [PASSAGE])
    models = FakeModels(by_model={CLAUDE: [cited(document.chunks[0])]})
    embedder = SpyEmbedder()
    eve = world.client_as(world.eve, world.acme, models=models, embedder=embedder)

    response = rag_run(eve, [world.contrats, projets])

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["model"], body["output"]) == (CLAUDE_REF, "Le préavis est de trois mois [1].")
    assert models.calls == [CLAUDE]
    assert embedder.queries == [QUESTION]
    [conversation] = conversations_of(world, world.acme, world.eve)
    assert str(conversation["id"]) == body["thread_id"]
    assert (conversation["agent_name"], conversation["model_id"]) == ("rag", CLAUDE)
    assert conversation_bases(world, world.eve, body["thread_id"]) == {
        world.contrats.id,
        projets.id,
    }
    run = last_run_entry(world)
    assert (run["actor_user_id"], run["outcome"], run["target_id"]) == (
        world.eve.id,
        "success",
        "rag",
    )
    assert run["details"]["result"] == "completed"
    assert QUESTION not in str(run) and PASSAGE not in str(run)


def test_assistant_has_no_knowledge_base_access(kb_world: World) -> None:
    """AC-61 (FR-51): `assistant`'s tools are unchanged (none reaches a knowledge base) and its
    spec uses none; a run of `assistant` that names bases (even an empty list) is refused as
    invalid, in both modes, before any model and without any conversation. Without bases, it
    runs as before."""
    world = kb_world
    models = FakeModels(default=["Comme avant"])
    eve = world.client_as(world.eve, world.acme, models=models)

    refusals = [
        rag_run(eve, bases, mode=mode, agent="assistant")
        for bases in ([world.contrats], [])
        for mode in MODES
    ]

    assert [tool.name for tool in TOOLS] == ["get_current_time"]
    assert AGENTS["assistant"].uses_knowledge_bases is False
    for response in refusals:
        assert_refused_before_anything(response, 422, KNOWLEDGE_BASES_NOT_SUPPORTED, models)
    assert conversations_of(world, world.acme, world.eve) == []
    unchanged = rag_run(eve, None, agent="assistant")
    assert (unchanged.status_code, unchanged.json()["output"]) == (200, "Comme avant")
    assert models.calls == [CLAUDE]


@pytest.mark.parametrize("moment", ["start"])
def test_embedding_unavailable_refused_before_conversation(kb_world: World, moment: str) -> None:
    """R8 (amended after T001): the embedding service is down when Eve starts a conversation on
    « Contrats »: 503 `embedding_model_unavailable` in JSON (also for a stream: before any SSE),
    no conversation, no model built or called, and the refusal journaled `agent.run` like the
    refusals of the model decision (the decided model, never the question). (`next_message`:
    T049.)"""
    world = kb_world
    world.indexed_document(world.contrats, [PASSAGE])
    models = FakeModels(default=["Jamais"])
    eve = world.client_as(
        world.eve, world.acme, models=models, embedder=FakeEmbedder(available=False)
    )

    for mode in MODES:
        response = rag_run(eve, [world.contrats], "Mon secret 4242", mode=mode)

        assert_refused_before_anything(response, 503, EMBEDDING_UNAVAILABLE, models)
        last = world.audit(world.acme)[-1]
        assert (last["actor_user_id"], last["action"], last["outcome"]) == (
            world.eve.id,
            "agent.run",
            "denied",
        )
        assert (last["target_type"], last["target_id"]) == ("agent", "rag")
        assert last["details"] == {
            "model_id": CLAUDE,
            "provider": "anthropic",
            "mode": mode,
            "result": "refused",
            "reason": "embedding_model_unavailable",
        }
    assert conversations_of(world, world.acme, world.eve) == []
    assert "4242" not in str(world.audit(world.acme))


# --- T047, additions: the question's bound, the order of the checks, the paths not ready yet ---


def test_rag_question_longer_than_2000_characters_is_422(kb_world: World) -> None:
    """Decision after T045 (plan, « Note après T047 »): the question of a RAG run has the bound of
    the direct search: 1 to 2 000 characters once its surrounding blanks are stripped. Beyond, or
    blanks only: 422 of validation, the same error as the direct search's (only the location
    differs), in both modes, before any base is read, any model and any vector. Exactly 2 000
    characters run, with the stripped question embedded. `assistant`'s contract is unchanged: a
    longer message still runs."""
    world = kb_world
    world.indexed_document(world.contrats, [PASSAGE])
    models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND] Rien.", "Long", "Assistant"]})
    embedder = SpyEmbedder()
    eve = world.client_as(world.eve, world.acme, models=models, embedder=embedder)
    too_long = "a" * 2001

    refused = [rag_run(eve, [world.contrats], too_long, mode=mode) for mode in MODES]
    blank = rag_run(eve, [world.contrats], "   \n ")
    search_too_long = eve.post(
        "/api/knowledge-bases/search",
        json={"query": too_long, "knowledge_base_ids": ids_of([world.contrats])},
    )
    search_blank = eve.post(
        "/api/knowledge-bases/search",
        json={"query": "   \n ", "knowledge_base_ids": ids_of([world.contrats])},
    )

    def relocated(response: httpx.Response) -> list[dict[str, Any]]:
        detail: list[dict[str, Any]] = response.json()["detail"]
        return [{**error, "loc": error["loc"][-1:]} for error in detail]

    for response in refused:
        assert response.status_code == 422, response.text
        assert response.headers["content-type"] == "application/json"
        assert [error["loc"] for error in response.json()["detail"]] == [["body", "message"]]
        assert relocated(response) == [{**relocated(search_too_long)[0], "loc": ["message"]}]
    assert blank.status_code == 422
    assert relocated(blank) == [{**relocated(search_blank)[0], "loc": ["message"]}]
    assert (models.calls, models.built, embedder.queries) == ([], [], [])
    assert conversations_of(world, world.acme, world.eve) == []

    at_bound = rag_run(eve, [world.contrats], f"  {'b' * 2000}  ")
    assistant = rag_run(eve, None, too_long, agent="assistant")

    assert at_bound.status_code == 200, at_bound.text
    assert embedder.queries == ["b" * 2000]
    assert (assistant.status_code, assistant.json()["output"]) == (200, "Long")


def test_start_checks_in_order(kb_world: World) -> None:
    """The order of the checks (module docstring): the question before the bases, the number of
    bases before reading any, every base before the model decision, the model decision before the
    vector. Each time the earlier refusal wins, and nothing is embedded, built or called."""
    world = kb_world
    models = FakeModels(default=["Jamais"])
    embedder = SpyEmbedder()
    carole = world.client_as(world.carole, world.acme, models=models, embedder=embedder)
    unavailable = world.client_as(
        world.carole, world.acme, models=models, embedder=FakeEmbedder(available=False)
    )
    eleven_with_rh = [world.rh.id, *(uuid.uuid4() for _ in range(10))]

    question_first = rag_run(carole, [world.rh], "a" * 2001)
    count_first = rag_run(carole, eleven_with_rh)
    bases_first = rag_run(carole, [world.rh], model_id=OPENAI)
    decision_first = rag_run(unavailable, [world.contrats], model_id=OPENAI)

    assert question_first.status_code == 422
    assert question_first.json()["detail"][0]["loc"] == ["body", "message"]
    assert_refused_before_anything(count_first, 422, KNOWLEDGE_BASES_REQUIRED, models)
    assert_refused_before_anything(bases_first, 404, KB_NOT_FOUND, models)
    assert_refused_before_anything(decision_first, 403, MODEL_NOT_ALLOWED, models)
    assert embedder.queries == []
    assert conversations_of(world, world.acme, world.carole) == []


def test_rag_follow_up_and_stream_not_available_yet(kb_world: World) -> None:
    """Until T049 (next message) and T050 (SSE of the RAG agent): a RAG run with a `thread_id`,
    or streamed, is refused with 501 `not_implemented` in JSON, before any conversation is created
    and any model is called (the refusals of the checks above still come first). Removed by T049
    and T050."""
    world = kb_world
    world.indexed_document(world.contrats, [PASSAGE])
    models = FakeModels(default=["Jamais"])
    eve = world.client_as(world.eve, world.acme, models=models)

    follow_up = rag_run(eve, [world.contrats], thread_id=str(uuid.uuid4()))
    streamed = rag_run(eve, [world.contrats], mode="stream")
    streamed_refusal = rag_run(eve, [world.rh], mode="stream")

    for response in (follow_up, streamed):
        assert response.status_code == 501, response.text
        assert response.headers["content-type"] == "application/json"
        assert response.json()["code"] == "not_implemented"
    assert "event:" not in streamed.text and sse_events(streamed.text) == []
    assert_refused_before_anything(streamed_refusal, 404, KB_NOT_FOUND, models)
    assert conversations_of(world, world.acme, world.eve) == []


def test_rag_outcomes_mirror_the_database_and_the_graph() -> None:
    """Contract (plan « Schémas Pydantic »): `RagResult.outcome` has exactly the outcomes of the
    RAG graph and of the `conversation_messages.outcome` constraint."""
    assert get_args(RagOutcome) == RAG_OUTCOME_VALUES == get_args(Outcome)


class PoolProbeEmbedder(FakeEmbedder):
    """A `FakeEmbedder` that runs `probe()` each time it embeds a question."""

    def __init__(self) -> None:
        super().__init__()
        self.probe: Any = None

    def embed_query(self, text: str) -> list[float]:
        if self.probe is not None:
            self.probe()
        return super().embed_query(text)


def test_no_db_connection_held_during_rag_embedding_and_invoke(kb_world: World) -> None:
    """Backend rules (« aucune connexion ni verrou pendant l'appel au modèle ») and T040's choice
    for the vector: while the question is embedded, the pool has no connection checked out and
    the conversation does not exist yet; while the model answers, the pool has none either (the
    search's short transaction is closed) and the conversation, with its bases, is committed."""
    world = kb_world
    world.indexed_document(world.contrats, [PASSAGE])
    model = PoolProbeModel(messages=iter([AIMessage(content="[NOT_FOUND] Rien.")]))
    embedder = PoolProbeEmbedder()
    app: FastAPI = create_test_app(
        world.clock, world.fake_google, models=lambda _entry: model, embedder=embedder
    )
    observed: list[tuple[str, int, int]] = []

    def probe(moment: str) -> Any:
        def run() -> None:
            checked_out = app.state.engine.pool.checkedout()
            observed.append(
                (moment, checked_out, len(conversations_of(world, world.acme, world.eve)))
            )

        return run

    embedder.probe = probe("embedding")
    model.probe = probe("model")
    with client_for(app) as client:
        act_as(client, world.eve, world.acme)
        response = rag_run(client, [world.contrats])

    assert response.status_code == 200, response.text
    assert response.json()["output"] == "Rien."
    assert observed == [("embedding", 0, 0), ("model", 0, 1)]
    [conversation] = conversations_of(world, world.acme, world.eve)
    assert conversation_bases(world, world.eve, str(conversation["id"])) == {world.contrats.id}
