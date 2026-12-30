"""Each part of the Analyst refuses by itself (spec 012, T014; FR-25, AC-21): called alone, without
the Analyst nor the step before, with a document or a base out of reach, a model not permitted, a
limit already reached, or an approval given by someone else. Nothing ever reaches the model."""

import ast
import inspect
import textwrap
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.agents.blocks import read, search, write
from app.agents.blocks.limits import AnalysisStopped, LimitReached, Meter, ModelNotPermitted
from app.agents.blocks.read import DocumentNotes, read_document
from app.agents.blocks.search import find_documents, ranking_vector, search_passages
from app.agents.blocks.write import AccessLost
from app.agents.rag.citations import short_id
from app.core.errors import ApiError
from app.services import analyses
from app.services.document_access import DocumentAccess
from tests.agents.bench import Bench, forbidden, model_of, planned
from tests.agents.test_blocks_limits import request
from tests.agents.test_blocks_write import notes_of
from tests.conftest import settings_for_tests
from tests.factories import IndexedDocument
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels
from tests.services.test_analyses import approve

APP = Path(__file__).resolve().parents[2] / "app"

# --- the matrix: part x refusal ---

Part = Callable[[Any, DocumentAccess, Meter, IndexedDocument], Awaitable[Any]]


async def _search(
    model: Any, access: DocumentAccess, meter: Meter, document: IndexedDocument
) -> Any:
    return await search_passages(access, meter, "Préavis")


async def _rank(model: Any, access: DocumentAccess, meter: Meter, document: IndexedDocument) -> Any:
    return await ranking_vector(access, meter, "Préavis")


async def _read(model: Any, access: DocumentAccess, meter: Meter, document: IndexedDocument) -> Any:
    share = planned(document, 7)
    return await read_document(
        model, access, meter, share, understanding="Préavis", near=None, notes_bytes=4_000
    )


async def _write(
    model: Any, access: DocumentAccess, meter: Meter, document: IndexedDocument
) -> Any:
    notes = [notes_of(document, "Trois mois")]
    return await write.write(
        model, access, meter, request="Compare", understanding="Préavis", documents=notes
    )


async def _write_from_passages(
    model: Any, access: DocumentAccess, meter: Meter, document: IndexedDocument
) -> Any:
    found = [notes_of(document, "Trois mois")]
    return await write.write_from_passages(
        model, access, meter, documents=found, messages_of=lambda given: request()
    )


async def _rewrite(
    model: Any, access: DocumentAccess, meter: Meter, document: IndexedDocument
) -> Any:
    source = document.chunks[0]
    text = write.WrittenText(f"Trois mois [{short_id(source)}]", (source,), (source,))
    return await write.rewrite(
        model, access, meter, previous=text, messages_of=lambda given: request()
    )


async def _find(model: Any, access: DocumentAccess, meter: Meter, document: IndexedDocument) -> Any:
    found = await find_documents(
        access, meter, text="Préavis", recent_days=None, max_documents=3, now=datetime.now(UTC)
    )
    return list(found.documents)


async def _write_from(
    model: Any, access: DocumentAccess, meter: Meter, document: IndexedDocument
) -> Any:
    source = document.chunks[0]
    text = write.WrittenText(f"Trois mois [{short_id(source)}]", (source,), (source,))
    return await write.write_from(
        model,
        access,
        meter,
        documents=[notes_of(document, "Trois mois")],
        texts=[text],
        messages_of=lambda given: request(),
    )


async def _limit(
    model: Any, access: DocumentAccess, meter: Meter, document: IndexedDocument
) -> Any:
    return await meter.call(model, request(), stage="read")


PARTS: dict[str, Part] = {
    "search": _search,
    "rank": _rank,
    "read": _read,
    "write": _write,
    "write from passages": _write_from_passages,
    "rewrite": _rewrite,
    "find": _find,
    "write from everything": _write_from,
    "limit": _limit,
}
# What each part answers to each refusal: an exception, or its value for « nothing ».
UNREAD = "unread"
EXPECTED: dict[tuple[str, str], Any] = {
    ("search", "unreadable"): [],
    ("read", "unreadable"): UNREAD,
    ("write", "unreadable"): AccessLost,
    ("write from passages", "unreadable"): AccessLost,
    ("rewrite", "unreadable"): AccessLost,
    ("find", "unreadable"): [],
    ("write from everything", "unreadable"): AccessLost,
    ("search", "limit"): LimitReached,
    ("rank", "limit"): LimitReached,
    ("read", "limit"): UNREAD,
    ("write", "limit"): LimitReached,
    ("write from passages", "limit"): LimitReached,
    ("rewrite", "limit"): LimitReached,
    ("write from everything", "limit"): LimitReached,
    ("limit", "limit"): LimitReached,
    **{(part, "model"): ModelNotPermitted for part in PARTS},
    **{(part, "another person"): AnalysisStopped for part in PARTS},
    **{(part, "another organization"): AnalysisStopped for part in PARTS},
}


@pytest.mark.parametrize(
    ("part", "refusal"), list(EXPECTED), ids=[f"{part} - {refusal}" for part, refusal in EXPECTED]
)
async def test_each_block_refuses_by_itself(bench: Bench, part: str, refusal: str) -> None:
    world = bench.world
    # Each person holds a document they can read: only the approval is not theirs.
    person, base, org = world.carole, world.contrats, world.acme
    if refusal == "another person":
        person = world.eve
    if refusal == "another organization":
        person, base, org = world.gina, world.ventes, world.globex
    document = world.indexed_document(base, ["Préavis"])
    analysis = await approve(bench.desk, await bench.desk.plan(await bench.desk.conversation()))
    if refusal == "unreadable":
        bench.leave(base)
    access = DocumentAccess(
        bench.engine,
        bench.approval(analysis, person).principal,
        org,
        [base.id],
        drive=None,
        embedder=world.embedder,
        settings=settings_for_tests(),
        clock=world.clock,
    )
    options: dict[str, Any] = {}
    if refusal == "model":
        options["still_permitted"] = forbidden
    if refusal == "limit":
        options |= {"spent_micros": 5_000_000, "searches_used": 20}
    meter = bench.meter(bench.approval(analysis, person, org), **options)
    models = FakeModels(default=[f"Trois mois [{short_id(document.chunks[0])}]"])

    outcome: Any
    try:
        outcome = await PARTS[part](model_of(models), access, meter, document)
    except Exception as error:
        outcome = type(error)
    if isinstance(outcome, DocumentNotes):
        assert outcome.lines == outcome.passages == ()
        outcome = outcome.reading
    assert outcome == EXPECTED[part, refusal]
    assert models.received == []


APPROVALS = {
    "document out of the plan": (422, "documents_not_in_plan"),
    "base or model": (409, "conversation_model_not_confidential"),
    "limit": (409, "analysis_already_running"),
    "another person": (404, "conversation_not_found"),
    "another organization": (404, "conversation_not_found"),
}


@pytest.mark.parametrize("refusal", list(APPROVALS))
async def test_approval_refuses_by_itself(bench: Bench, refusal: str) -> None:
    """The fifth part, « Faire valider » (`services/analyses.py`): nothing starts."""
    world, desk = bench.world, bench.desk
    if refusal == "limit":
        await bench.approved()
    plan = await desk.plan(await desk.conversation())
    kept = [document.document_id for document in plan.documents]
    if refusal == "document out of the plan":
        kept.append(uuid.uuid4())
    person, org = world.carole, world.acme
    if refusal == "another person":
        person = world.alice
    if refusal == "another organization":
        person, org = world.gina, world.globex

    async def still_permitted(asked: analyses.Analysis) -> None:
        if refusal == "base or model":
            raise ApiError(409, "conversation_model_not_confidential", "No.")

    with pytest.raises(ApiError) as refused:
        async with desk.as_person(person, org) as db:
            await analyses.approve(
                db,
                plan.id,
                kept,
                still_permitted=still_permitted,
                catalog=TEST_CATALOG,
                now=world.now,
            )
    assert (refused.value.status_code, refused.value.code) == APPROVALS[refusal]
    assert desk.statuses()[plan.id] == "pending"


# --- the code: no other way in ---


def test_access_and_meter_cannot_be_forgotten() -> None:
    """FR-25: the access and the meter are mandatory for every part that reads or calls the model
    (`checks` call no model, `read_documents` leaves the access to its `read_one`), as are the check
    of the model and the run, for it."""
    checks = ("read_again", "show_again", "verify", "passages_of", "gathered")
    parts = {
        name: inspect.signature(function).parameters
        for module in (search, read, write)
        for name, function in inspect.getmembers(module, inspect.iscoroutinefunction)
        if function.__module__ == module.__name__ and not name.startswith("_")
    }
    assert set(parts) == {
        "search_passages",
        "ranking_vector",
        "find_documents",
        "passages_of",
        "read_document",
        "read_documents",
        "write",
        "write_from_passages",
        "write_from",
        "gathered",  # spec 044
        "rewrite",
        "read_again",
        "show_again",
        "verify",
    }
    for name, parameters in parts.items():
        needed = ("access",) if name in checks else ("access", "meter")
        for wanted in ("meter",) if name == "read_documents" else needed:
            assert parameters[wanted].default is inspect.Parameter.empty, (name, wanted)
    meter = inspect.signature(Meter).parameters
    for wanted in ("entry", "limits", "still_permitted", "run"):
        assert meter[wanted].default is inspect.Parameter.empty, wanted


# What belongs to one caller of the parts: they serve the workflows too (spec 018).
CALLERS = (
    "app.services.analyses",
    "app.services.workflow_runs",
    "app.agents.analyst",
    "app.agents.workflow",
    "app.agents.mission",
    "app.agents.capabilities",
    "app.api",
)


def imports_of_callers(source: str) -> list[str]:
    """The modules of `CALLERS` that `source` imports, or names in a string; every relative import,
    which would hide them."""
    named: list[str] = []
    relative: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            named += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            package = node.module or ""
            found = [package, *(f"{package}.{alias.name}" for alias in node.names)]
            (relative if node.level else named).extend(found)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            named.append(node.value)
    known = {name for name in named if any(f"{name}.".startswith(f"{c}.") for c in CALLERS)}
    return sorted(known.union(relative))


def test_blocks_do_not_know_the_analyses() -> None:
    """Spec 018 (plan « Ce qui change dans les blocs »): whoever calls a part gives it what is its
    own: whether its run goes on, its texts, its shares."""
    for wrong in (
        "from app.services import analyses",
        "from app.services.analyses import keep_running",
        "import app.services.analyses as service",
        "import_module('app.services.analyses')",
        "from app.agents.analyst.prompts import SELECT_PROMPT",
        "from ...services import analyses",
        "def call():\n    from app.services import analyses",
    ):
        assert imports_of_callers(wrong), wrong
    assert not imports_of_callers("from app.schemas.analyses import AnalysisLimit")

    sources = {path.name: path for path in (APP / "agents" / "blocks").rglob("*.py")}
    assert {"limits.py", "read.py", "search.py", "write.py"} <= set(sources)
    found = {
        name: known
        for name, path in sources.items()
        if (known := imports_of_callers(path.read_text(encoding="utf-8")))
    }
    assert found == {}


# The parts that write a call. Two of them write that of the Analyst when they are not told: a
# workflow that forgets it would read and write with the wrong rules, without any error.
WRITERS = ("read_document", "write", "write_from_passages", "rewrite")
# (`write_from` has no default.)
ANALYST_MESSAGES = ("read_messages", "write_messages")


def forgotten_messages(source: str) -> list[str]:
    """What `source` does with these parts otherwise than calling them with a `messages_of` of its
    own: the argument missing or hidden in `**`, a part handed over or renamed, the messages of the
    Analyst used."""
    tree, found, called = ast.parse(source), [], set()
    named: dict[ast.expr, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                if alias.name in WRITERS and module == "app.agents.blocks" and alias.asname is None:
                    found.append(f"import {alias.name}")  # the module `write`, taken for the part
                elif alias.name in WRITERS and alias.asname and module != "app.agents.blocks":
                    found.append(f"import {alias.name} as {alias.asname}")
                elif alias.name in ANALYST_MESSAGES and module == "app.agents.blocks.prompts":
                    found.append(f"import {alias.name}")
        elif isinstance(node, ast.Name | ast.Attribute):
            name = node.id if isinstance(node, ast.Name) else node.attr
            if name in WRITERS:
                named[node] = name
        elif isinstance(node, ast.Constant) and node.value in WRITERS:
            found.append(f"string {node.value}")
        elif isinstance(node, ast.Call) and any(k.arg == "messages_of" for k in node.keywords):
            called.add(node.func)
    return sorted([*found, *(name for node, name in named.items() if node not in called)])


@pytest.mark.parametrize(
    "source",
    [
        "from app.agents.blocks.read import read_document\nawait read_document(model, access)",
        "from app.agents.blocks.write import write\nawait write(model, access, **options)",
        "from app.agents.blocks import write as part\nawait part.write(model, access)",
        "from app.agents.blocks.write import write as part\nawait part(model, access)",
        "from app.agents.blocks.write import write\ncall = write",
        "partial(read_document, model)",
        "getattr(part, 'write')(model)",
        "from app.agents.blocks.prompts import read_messages",
    ],
)
def test_finder_flags_forgotten_messages(source: str) -> None:
    assert forgotten_messages(source)


def test_a_workflow_always_writes_its_own_messages() -> None:
    """Spec 018, T009: nothing under `agents/workflow/` relies on the default of a part."""
    assert not forgotten_messages("await part.write(model, access, messages_of=mine)")
    sources = {
        path.name: path.read_text(encoding="utf-8")
        for path in (APP / "agents" / "workflow").rglob("*.py")
    }
    assert {
        name: found for name, text in sources.items() if (found := forgotten_messages(text))
    } == {}
    everything = "".join(sources.values())
    assert all(f".{part}(" in everything for part in WRITERS)  # they are looked for where they are


# Every way to run a chat model, or to hand it to something that runs it.
MODEL_CALLS = frozenset(
    {
        *(
            "invoke",
            "ainvoke",
            "stream",
            "astream",
            "astream_events",
            "astream_log",
            "stream_events",
        ),
        *(
            "batch",
            "abatch",
            "batch_as_completed",
            "abatch_as_completed",
            "transform",
            "atransform",
        ),
        *(
            "generate",
            "agenerate",
            "generate_prompt",
            "agenerate_prompt",
            "_generate",
            "_agenerate",
        ),
        *("_stream", "_astream", "bind", "bind_tools", "with_structured_output", "with_retry"),
        *("with_fallbacks", "with_config", "pipe", "as_tool"),
        *("create_agent", "create_react_agent", "create_deep_agent"),
    }
)


def model_calls(source: str) -> list[str]:
    """The names above that `source` uses, as an attribute, a name, an import or a string."""
    found = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Attribute):
            names = [node.attr]
        elif isinstance(node, ast.Name):
            names = [node.id]
        elif isinstance(node, ast.ImportFrom | ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names = [node.value]
        found += [name for name in names if name in MODEL_CALLS]
    return sorted(found)


@pytest.mark.parametrize(
    "source",
    [
        "await model.ainvoke(messages)",
        "async for token in model.astream(messages): ...",
        "model.with_structured_output(Plan)",
        "ask = model.ainvoke",
        "getattr(model, 'ainvoke')(messages)",
        "from langchain.agents import create_agent",
    ],
)
def test_finder_flags_synthetic_calls(source: str) -> None:
    assert model_calls(source)


def test_only_the_meter_calls_a_model() -> None:
    """AC-21: `agents/blocks/` and the agents made of them reach a model by `Meter.call` only."""
    sources = {
        path.relative_to(APP).as_posix(): path.read_text(encoding="utf-8")
        for package in ("blocks", "analyst", "workflow", "proposal", "capabilities", "mission")
        for path in (APP / "agents" / package).rglob("*.py")
    }
    assert {f"agents/blocks/{name}.py" for name in ("limits", "search", "read", "write")} <= set(
        sources
    )
    found = {name: calls for name, source in sources.items() if (calls := model_calls(source))}
    assert found == {"agents/blocks/limits.py": ["ainvoke", "bind_tools"]}
    method = textwrap.dedent(inspect.getsource(Meter.call))
    assert model_calls(method) == ["ainvoke", "bind_tools"]
