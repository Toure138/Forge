"""The ways to carry out a mission (spec 032, FR-6 to FR-9; plan P4; spec 033, plan P8).

A mode is a function of a `Place` (a person, their browser, their bases, the model) and of a
request; `MODES` names them: adding one touches neither the missions nor the results of the others
(FR-8). The Missions have four: with their tasks together or one by one, with their result verified
or not (spec 034, plan P13), to know what each brings. Those of the spec 038 (plan P7) let Forge
choose how to treat the request, then differ by their models only: one rank for everything, or the
automatic choice, alone or with one of the settings of the context. That of the spec 039 carries a
Mission out, makes a method from it, and measures its launch only.

« Question », « Analyst » and « Missions » go through the routes of Forge, as the interface does.
The single model and the witness read by `DocumentAccess`, and their citations are checked by the
same functions as those of Forge.
"""

import asyncio
from collections.abc import Callable, Coroutine, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any, Final, cast
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.blocks.limits import CALL_TIME, MAX_INPUT_BYTES
from app.agents.rag.citations import cited_chunk_ids, verify_citations
from app.auth.dependencies import Principal
from app.core.llm import ModelEntry, input_bytes
from app.core.llm.factory import ModelFactory
from app.schemas.models import Strength
from app.services.document_access import DocumentAccess
from tests.evaluations.campaign import sse_events
from tests.evaluations.execution import CampaignRefused
from tests.missions.grading import Reply
from tests.missions.meter import Meter, Stopped
from tests.missions.witness import (
    RULES,
    Reading,
    documents_zone,
    request_zone,
    witness,
)

ALONE_PROMPT: Final = f"""\
You carry out the request of a person from their documents, all given below, in one answer.

{RULES}"""


@dataclass(frozen=True)
class Place:
    client: TestClient
    principal: Principal
    organization_id: UUID
    bases: tuple[UUID, ...]
    entry: ModelEntry
    models: ModelFactory  # metered
    meter: Meter
    ranks: Mapping[Strength, ModelEntry] = field(default_factory=dict)
    automatic: bool = False  # Forge chose `entry`


@dataclass(frozen=True)
class Treated:
    """What a mode gave: the reply to grade, its citations, its readings of documents."""

    reply: Reply
    kept: tuple[UUID, ...] = ()  # the passages cited, checked
    readings: int = 0
    turns_over: bool = False


Mode = Callable[[Place, str], Treated]


# --- through the routes of Forge ---


def _stream(place: Place, path: str, body: Mapping[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    response = place.client.post(path, json=body)
    if response.status_code != 200:
        code = response.json().get("code") if response.content else None
        raise CampaignRefused(f"Forge a refusé {path} ({response.status_code}, {code}).")
    return list(sse_events(response.text))


def _event(events: Sequence[tuple[str, dict[str, Any]]], name: str) -> dict[str, Any] | None:
    return next((data for event, data in events if event == name), None)


def _asked(place: Place, request: str) -> dict[str, Any]:
    bases = [str(base) for base in place.bases]
    asked = {"message": request, "knowledge_base_ids": bases, "model_id": place.entry.id}
    return asked | ({"automatic": True} if place.automatic else {})


def _treated(place: Place, final: dict[str, Any] | None, readings: int = 0) -> Treated:
    raw = place.meter.written
    if final is None:  # stopped, or failed: what was streamed was never checked
        return Treated(Reply(raw=raw, shown=raw), readings=readings)
    citations = final["citations"]
    reply = Reply(
        raw=raw,
        shown=final["text"],
        cited=tuple(dict.fromkeys(citation["document_name"] for citation in citations)),
        found_nothing=final["outcome"] != "answered",
    )
    return Treated(reply, tuple(UUID(c["chunk_id"]) for c in citations), readings)


def question(place: Place, request: str) -> Treated:
    events = _stream(place, "/api/agents/rag/stream", _asked(place, request))
    return _treated(place, _event(events, "final"))


def analyst(place: Place, request: str) -> Treated:
    """Its plan is approved as it is, whole, by the person of the mission."""
    events = _stream(place, "/api/agents/analyst/stream", _asked(place, request))
    plan = _event(events, "plan")
    if plan is None:
        return _treated(place, _event(events, "final"))
    chosen = {"document_ids": [document["document_id"] for document in plan["documents"]]}
    events = _stream(place, f"/api/analyses/{plan['analysis_id']}/approve", chosen)
    final = _event(events, "final")
    steps = [data.get("documents_read") or 0 for name, data in events if name == "step"]
    if final is None:
        return _treated(place, None, max(steps, default=0))
    read = sum(document["reading"] != "unread" for document in final["readings"])
    return _treated(place, final, read)


# What the bench answers to questions, once: the missions of the dataset say all that they can.
NO_ANSWER: Final = "Fais au mieux avec ce que tu as, et dis ce que tu supposes."


def _graph(*, parallel: int, verify: bool) -> Mode:
    """The Missions with these settings of the operator, whatever those of the bench."""

    def carried_out(place: Place, request: str) -> Treated:
        with _set(place, missions_parallel=parallel, missions_verify=verify):
            return _mission(place, request)

    return carried_out


@contextmanager
def _set(place: Place, *, cache: bool = False, **changes: Any) -> Iterator[None]:
    """The application of the person with other settings, as `create_app` reads them."""
    state = cast(FastAPI, place.client.app).state
    settings, catalog = state.settings, state.catalog
    state.settings = settings.model_copy(update=changes)
    state.catalog = catalog.cached() if cache else catalog
    try:
        yield
    finally:
        state.settings, state.catalog = settings, catalog


def _mission(place: Place, request: str) -> Treated:
    return _followed(place, request)[0]


def _followed(place: Place, request: str) -> tuple[Treated, str | None]:
    """A Mission (spec 033): its plan is approved as it is, by the person of the mission. A simple
    request goes to « Question », as the interface proposes. Its id, when its result is complete."""
    stream = "/api/agents/mission/stream"
    events = _stream(place, stream, _asked(place, request))
    made = _event(events, "mission")
    if made is not None and made["status"] == "asking":
        thread = (_event(events, "metadata") or {})["thread_id"]
        events = _stream(place, stream, {"message": NO_ANSWER, "thread_id": thread})
        made = _event(events, "mission")
    if made is None:
        return _treated(place, None), None
    if made["status"] == "simple":
        return question(place, request), None
    if made["offer"] is None:  # nothing that Forge can do
        shown = "\n".join(made["not_possible"])
        return Treated(Reply(raw=place.meter.written, shown=shown, found_nothing=True)), None
    return _approved(place, made)


def _approved(place: Place, made: Mapping[str, Any]) -> tuple[Treated, str | None]:
    agreed = {"offer": made["offer"]["fingerprint"]}
    events = _stream(place, f"/api/missions/{made['mission_id']}/approve", agreed)
    final = _event(events, "final")
    if final is None:
        return _treated(place, None), None
    read = sum(document["reading"] != "unread" for document in final["readings"])
    complete = made["mission_id"] if final["ending"] == "complete" else None
    return _treated(place, final, read), complete


def replayed(place: Place, request: str) -> Treated:
    """A Mission, then the method that a person makes from it, its texts as they are proposed
    (spec 039): only the launch of the method is measured. Without a complete result there is no
    method: the Mission is measured itself."""
    first, mission = _followed(place, request)
    if mission is None:
        return first
    draft = _json(place, "GET", f"/api/methods/draft?mission_id={mission}")
    if draft["variables"]:  # addresses of pages: the bench has no web
        return first
    tasks = [
        {key: task[key] for key in ("name", "instructions", "expected")}
        | {"knowledge_base_ids": [base["id"] for base in task["knowledge_bases"]]}
        for task in draft["tasks"]
    ]
    texts = {key: draft[key] for key in ("goal", "deliverable", "constraints", "expected_items")}
    body = texts | {"name": "Banc", "tasks": tasks, "mission_id": mission, "confirmed": True}
    method = _json(place, "POST", "/api/methods", body)
    place.meter.again()
    path = f"/api/methods/{method['id']}/launch"
    launched = _json(place, "POST", path, {"model_id": place.entry.id})
    return _approved(place, _json(place, "GET", f"/api/missions/{launched['mission_id']}"))[0]


def _json(place: Place, verb: str, path: str, body: Mapping[str, Any] | None = None) -> Any:
    response = place.client.request(verb, path, json=body)
    if response.is_error:
        code = response.json().get("code")
        raise CampaignRefused(f"Forge a refusé la méthode ({response.status_code}, {code}).")
    return response.json()


def direct(place: Place, request: str) -> Treated:
    """The assistant, which reads no document: its text is shown as it is."""
    asked = _asked(place, request)
    del asked["knowledge_base_ids"]
    _stream(place, "/api/agents/assistant/stream", asked)
    return Treated(Reply(raw=place.meter.written, shown=place.meter.written))


CARRIED_OUT: Final[Mapping[str, Mode]] = {
    "assistant": direct,
    "rag": question,
    "analyst": analyst,
    "mission": _mission,
}


def _chosen(rank: Strength | None = None, *, cache: bool = False, shares: bool = False) -> Mode:
    """Forge chooses how, as the interface asks it to; with the model of `rank` for everything, or
    with the one of each strength (None)."""

    def carried_out(place: Place, request: str) -> Treated:
        with _set(place, cache=cache, context_shares=shares):
            asked: dict[str, Any] = {
                "message": request,
                "knowledge_base_ids": [str(base) for base in place.bases],
            }
            if rank is not None:
                asked["model_id"] = place.ranks[rank].id
            response = place.client.post("/api/choices", json=asked)
            if response.status_code != 200:
                raise CampaignRefused(f"Forge a refusé de choisir ({response.status_code}).")
            choice = response.json()
            given = {entry.id: entry for entry in (place.entry, *place.ranks.values())}
            entry = given[choice["model"]["id"]]
            then = replace(place, entry=entry, automatic=rank is None)
            return CARRIED_OUT[choice["agent"]](then, request)

    return carried_out


# --- through the access to the documents ---


def _with_access(
    place: Place, work: Callable[[DocumentAccess], Coroutine[Any, Any, Treated]]
) -> Treated:
    """`work`, in the loop of the application of the person."""
    state = cast(FastAPI, place.client.app).state
    access = DocumentAccess(
        state.engine,
        place.principal,
        place.organization_id,
        place.bases,
        drive=None,  # the bench has no Drive
        embedder=state.embedder,
        settings=state.settings,
        clock=state.clock,
    )
    assert place.client.portal is not None
    return place.client.portal.call(work, access)


async def _checked(access: DocumentAccess, reading: Reading, raw: str) -> Treated:
    provided = list(reading.passages.values())
    citable = await access.still_citable(cited_chunk_ids(raw, provided))
    answer = verify_citations(raw, provided, citable)
    reply = Reply(
        raw=raw,
        shown=answer.answer,
        cited=tuple(dict.fromkeys(citation.document_name for citation in answer.citations)),
        found_nothing=answer.outcome != "answered",
    )
    kept = tuple(citation.chunk_id for citation in answer.citations)
    return Treated(reply, kept, len(reading.documents), reading.turns_over)


def alone(place: Place, request: str) -> Treated:
    """One call with every document this person may read in the bases of the mission."""

    async def work(access: DocumentAccess) -> Treated:
        reading, zones = Reading(), []
        for document in (await access.list_documents()).documents:
            text = await access.read(document.document_id, max_characters=document.characters)
            if text is not None:
                reading.saw(text.passages)
                reading.documents.append(text.document_id)
                zones.append(documents_zone(text.name, text.passages))
        content = f"<documents>\n{'\n'.join(zones)}\n</documents>\n{request_zone(request)}"
        messages = [SystemMessage(ALONE_PROMPT), HumanMessage(content)]
        if input_bytes(messages) > MAX_INPUT_BYTES:
            return Treated(Reply(out_of_capacity=True))
        try:
            async with asyncio.timeout(CALL_TIME.total_seconds()):
                answer = await place.models(place.entry).ainvoke(messages)
        except Exception as error:
            _told(place, error)
            return Treated(Reply(), readings=len(reading.documents))
        return await _checked(access, reading, answer.text)

    return _with_access(place, work)


def alone_witness(place: Place, request: str) -> Treated:
    async def work(access: DocumentAccess) -> Treated:
        reading = Reading()
        try:
            await witness(place.models(place.entry), access, request, reading)
        except Exception as error:
            _told(place, error)
        return await _checked(access, reading, reading.written)

    return _with_access(place, work)


def _told(place: Place, error: Exception) -> None:
    """A limit of the passage, or a model that failed (the meter counted it), ends the work: what
    was written is graded. A fault of the bench itself is never taken for a poor answer."""
    if not isinstance(error, Stopped) and not place.meter.errors:
        raise error


@dataclass(frozen=True)
class Named:
    label: str
    run: Mode = field(repr=False)


MODES: Final[dict[str, Named]] = {
    "alone": Named("Modèle seul", alone),
    "question": Named("Question", question),
    "analyst": Named("Analyste", analyst),
    "witness": Named("Témoin", alone_witness),
    "graph": Named("Missions", _graph(parallel=3, verify=True)),
    "graph-one-by-one": Named("Missions, une par une", _graph(parallel=1, verify=True)),
    "graph-unverified": Named("Missions, sans vérification", _graph(parallel=3, verify=False)),
    "graph-plain": Named("Missions, ni l'un ni l'autre", _graph(parallel=1, verify=False)),
    "replayed": Named("Missions, rejouée en méthode", replayed),
    "single-balanced": Named("Équilibré partout", _chosen("balanced")),
    "single-strong": Named("Fort partout", _chosen("strong")),
    "automatic": Named("Automatique", _chosen()),
    "automatic-cache": Named("Automatique, début en cache", _chosen(cache=True)),
    "automatic-shares": Named("Automatique, parts fixes", _chosen(shares=True)),
}
# Those that need a model of each strength (spec 038): these models are then part of the conditions.
RANKED: Final = frozenset(name for name in MODES if name.startswith(("single-", "automatic")))
# Those that carry the request out twice, and measure the second time only (spec 039): a passage may
# then cost twice its limit.
TWICE: Final = frozenset({"replayed"})
# Those of the starting measure of the spec 032: a later mode is asked for by its name.
STARTING: Final = ("alone", "question", "analyst", "witness")
