"""The work of each capability inside a Mission (spec 033, plan P4; FR-15, FR-18 to FR-21, FR-24):
what the function of the registry (`Declaration.run`) is given, and what it hands on.

A task receives the request, its own instructions, and the results of the tasks it waits for,
nothing else; what the result must hold is the same for all. A document is read once for all the
tasks that may receive it, and a search is made once (spec 034, plan P4): what they gave serves
again, with the rights of the moment. What is too long is given by its useful part (plan P5).

Tables are read, and calculated with, by Forge alone (spec 035, plan P4 and P7): the model only says
which operations to make, from the names of the columns and a few rows. Its answer is checked, asked
for once more if it is wrong, then nothing of it is kept.

A text already written may owe something to any document given to its writing: before
it serves again, all of them must still be readable, or it is left out whole.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Final
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.agents.blocks.ask_model import ask
from app.agents.blocks.limits import CallFailed, LimitReached
from app.agents.blocks.read import DocumentNotes, notes_share, read_document
from app.agents.blocks.search import Found, FoundDocument, passages_of, ranking_vector
from app.agents.blocks.useful import words_of
from app.agents.blocks.write import (
    PASSAGES_BYTES,
    AccessLost,
    Draft,
    Material,
    NothingRead,
    WrittenText,
    read_again,
    shortened,
    to_keep,
    verify,
)
from app.agents.capabilities.labels import Label, label_of, strictest
from app.agents.capabilities.registry import (
    CALCULATE,
    READ,
    RECIPE_ATTEMPTS,
    SEARCH,
    TABLE,
    WRITE,
)
from app.agents.mission.calculations import RecipeInput, by_id, inputs_of, with_sources
from app.agents.mission.checks import Claims, split_claims
from app.agents.mission.context import DocumentRead, Executing, Handed, NamedCalculation
from app.agents.mission.prompts import (
    USED_BY,
    TaskRequest,
    organization_origin,
    personal_origin,
    read_messages,
    recipe_messages,
    tool_origin,
    web_origin,
    write_messages,
)
from app.agents.rag.citations import NOT_FOUND, VerifiedAnswer, short_id
from app.calculation.recipe import Recipe, RecipeProblem, RecipeRefused, check
from app.calculation.values import MAX_TABLES, Column
from app.schemas.analyses import AnalysisLimit
from app.schemas.missions import MAX_TASK_NAME, MissionTask
from app.schemas.workflows import MAX_SEARCH_TEXT_LENGTH
from app.services.calculations import Calculated, Calculations, NotCalculable, OutOfReach
from app.services.document_access import DocumentAccess, PlannedReading
from app.services.outside import Outside
from app.services.search import Passage
from app.services.web_access import is_web
from app.services.web_access import passages_of as page_passages

# Of the texts that a reading receives, all together: the rest of the call is for the document.
RESULTS_BYTES: Final = 8_000
# Of the notes on one document, in a plan that may read many (plan P5): beyond what one call holds,
# the writer is given the useful ones.
FEWEST_NOTES_BYTES: Final = 8_000
MAX_RANKING_CHARACTERS: Final = 4_000
_MARKER: Final = re.compile(r"\s*\[[0-9a-f]{8}\]")
_SHAPE: Final = re.compile(r"[#*|_\s]+")


@dataclass(frozen=True)
class Work:
    """One task at work. `given`: the results it receives, each with the name of its task;
    `missing`: the names of those that gave nothing. `documents`: how many this search may take;
    `characters`: how much this reading may read: both set before anything runs, so that they do not
    depend on which task ends first. `readers`: the tasks for which a document is read, this one
    included. `places`: those of the parts that work together, one for each document read. `last`:
    this task gives the result. `label`: that of all that was read to write or to choose what this
    task may send out; `added`: by a revision (spec 037); `raised`: the strictest of the levels that
    went up since the Mission started.
    `on_limits` and `on_read` are told at once."""

    model: BaseChatModel
    context: Executing
    task: MissionTask
    given: Sequence[tuple[str, Handed]]
    missing: Sequence[str]
    documents: int
    characters: int
    places: asyncio.Semaphore
    on_limits: Callable[[Sequence[AnalysisLimit]], None]
    on_read: Callable[[int, int], None]
    readers: Sequence[MissionTask] = ()
    place: int = 0  # of the task
    last: bool = False
    label: Label = "public"
    added: bool = False
    raised: Callable[[], Awaitable[Label]] | None = None

    async def label_now(self) -> Label:
        """`label`, stricter once a base or a service that the Mission reads became so: asked again
        after each agreement, which may have waited (ADR-0033)."""
        if self.label == "public" or self.raised is None:
            return self.label
        return strictest([self.label, await self.raised()])

    @property
    def request(self) -> TaskRequest:
        items = self.context.plan.expected_items if self.context.verifying else ()
        slides = self.last and self.context.plan.slides
        return TaskRequest(self.context.request, self.task, tuple(self.readers), items, slides)

    @property
    def wanted(self) -> frozenset[str]:
        """The words of what is asked, to choose what to give of a long result."""
        items = (item.text for item in self.context.plan.expected_items)
        return words_of(self.task.instructions, self.task.expected, *items)

    @property
    def texts(self) -> list[tuple[str, WrittenText]]:
        return [(name, handed.text) for name, handed in self.given if handed.text is not None]

    @property
    def calculations(self) -> list[NamedCalculation]:
        """Those received, and those that the texts received were written from, each once."""
        known = {one.place: one for _, handed in self.given for one in handed.calculations}
        return [known[place] for place in sorted(known)]

    @property
    def found(self) -> Found:
        """The documents received, each one once."""
        documents: dict[UUID, FoundDocument] = {}
        for _, handed in self.given:
            for document in handed.found.documents if handed.found is not None else ():
                documents.setdefault(document.document_id, document)
        return Found(tuple(documents.values()))


@dataclass(frozen=True)
class Outcome:
    """`handed`: for the next tasks. `readings`: how documents were read. `answer`: the verified
    text of a writing, to show if it is the last one; `claims`: what it says of each expected
    item, without the passages whose rights were lost since; `cut`: the documents of which it was
    given only a part of the notes."""

    handed: Handed
    readings: tuple[DocumentRead, ...] = ()
    answer: VerifiedAnswer | None = None
    truncated: bool = False
    left_out: bool = False  # a text received could not serve
    claims: Claims = field(default_factory=dict)
    cut: frozenset[UUID] = frozenset()


Runner = Callable[[Work], Awaitable[Outcome]]


class NoUsableRecipe(NotCalculable):
    """Two answers of the model, and none that Forge can calculate."""

    def __init__(self) -> None:
        super().__init__("not_calculable")


async def _twice[Given](
    context: Executing,
    bases: Sequence[UUID] | None,
    attempt: Callable[[DocumentAccess], Awaitable[Given]],
) -> Given:
    """What the search service gives, for free: a second attempt has an access of its own. The
    limits, and the end of the run, are no failure of the service."""
    try:
        return await attempt(context.open_access(bases))
    except (LimitReached, AccessLost):
        raise
    except Exception:
        await context.meter.check()
        return await attempt(context.open_access(bases))


async def search(work: Work) -> Outcome:
    """« Chercher », in the bases of the task. After a text, for what it says as well."""
    context, task = work.context, work.task
    words = " ".join(task.instructions.split())
    for _, text in await _readable_texts(work):
        plain = _SHAPE.sub(" ", _MARKER.sub("", text or "")).strip()
        words = f"{words} {plain[:MAX_SEARCH_TEXT_LENGTH]}".strip()
    asked = task.max_documents or work.documents
    most = sum(t.max_documents or 0 for t in context.plan.tasks) or work.documents

    async def make() -> Found:
        return await _twice(
            context,
            task.knowledge_base_ids,
            lambda access: SEARCH.run(
                access,
                context.meter,
                text=words,
                recent_days=task.recent_days,
                max_documents=max(asked, most),
                now=context.now,
            ),
        )

    async def again(kept: Found) -> Found:
        ids = [document.document_id for document in kept.documents]
        listing = await _twice(
            context, task.knowledge_base_ids, lambda access: access.list_documents(ids)
        )
        readable = {document.document_id for document in listing.documents}
        return replace(
            kept, documents=tuple(d for d in kept.documents if d.document_id in readable)
        )

    key = ("search", words, frozenset(task.knowledge_base_ids), task.recent_days)
    async with work.places:
        found = await context.kept.once(key, make, again=again, worth=lambda _: True)
    allowed = min(asked, work.documents)
    limited = allowed < asked and (found.limited or len(found.documents) > allowed)
    found = Found(found.documents[:allowed], limited=limited)
    if limited:
        work.on_limits(["documents"])
    return Outcome(Handed(await _label(context, found.documents), found=found))


async def read(work: Work) -> Outcome:
    """« Lire », every document received, up to the first limit. `NothingRead`: not one of them."""
    context, meter, asked = work.context, work.context.meter, work.request
    documents = work.found.documents
    if not documents:
        return Outcome(Handed("public"))
    access = context.open_access(None)

    sought = "\n".join(reader.instructions for reader in work.readers or (work.task,))

    async def read_one(
        document: PlannedReading, /, *, near: Sequence[float] | None, notes_bytes: int
    ) -> DocumentNotes:
        async def make() -> DocumentNotes:
            results = await _readable_texts(work)  # with the rights of the moment, for each one
            shown = _within(results, RESULTS_BYTES, work.wanted)

            def messages(
                _: str, name: str, passages: Sequence[Passage], /, *, characters: int
            ) -> list[BaseMessage]:
                return read_messages(asked, shown, name, passages, characters=characters)

            return await read_document(
                work.model,
                access,
                meter,
                document,
                understanding=sought,
                near=near,
                notes_bytes=notes_bytes,
                messages_of=messages,
            )

        async def again(kept: DocumentNotes) -> DocumentNotes:
            await meter.check()
            citable = await access.still_citable(kept.to_check)
            if citable.issuperset(kept.to_check):
                return kept
            return DocumentNotes(kept.document_id)

        return await context.kept.once(
            ("read", document.document_id),
            make,
            again=again,
            worth=lambda notes: notes.reading != "unread",
        )

    async def near() -> Sequence[float] | None:
        text = sought[:MAX_RANKING_CHARACTERS]
        try:
            return await context.kept.once(
                ("near", text),
                lambda: _twice(context, None, lambda again: ranking_vector(again, meter, text)),
                again=_as_it_is,
                worth=bool,
            )
        except LimitReached:  # the beginning of each document, then
            return None

    notes = await READ.run(
        meter,
        documents,
        read_one=read_one,
        near=near,
        on_limits=work.on_limits,
        on_read=lambda done: work.on_read(sum(d.reading != "unread" for d in done), len(documents)),
        places=work.places,
        characters=work.characters,
        notes_bytes=max(FEWEST_NOTES_BYTES, notes_share(meter.max_documents)),
    )
    if all(document.reading == "unread" for document in notes):
        ids = [document.document_id for document in documents]
        listing = await context.open_access(None).list_documents(ids)
        raise NothingRead if listing.documents else AccessLost
    return Outcome(
        Handed(await _label(context, documents), notes=tuple(notes)),
        readings=_readings(documents, notes),
    )


async def _as_it_is[T](kept: T) -> T:
    return kept


async def table(work: Work) -> Outcome:
    """« Lire un tableau », of every Excel or CSV file received. `NotCalculable`: none, or one that
    cannot be read whole."""
    context, documents = work.context, work.found.documents
    async with work.places:
        await context.meter.check()
        with _told_why(context):
            tables = await TABLE.run(
                _calculations(context),
                context.open_access(None),
                documents,
                named=work.task.instructions,
            )
    used = {one.source.document_id for one in tables}
    opened = [document for document in documents if document.document_id in used]
    return Outcome(
        Handed(await _label(context, opened), tables=tuple(tables)),
        readings=tuple(DocumentRead(d.document_id, d.knowledge_base_id, "full") for d in opened),
    )


async def calculate(work: Work) -> Outcome:
    """« Calculer »: the model proposes, Forge checks and calculates."""
    context = work.context
    shown, inputs = inputs_of(handed for _, handed in work.given)
    async with work.places:
        with _told_why(context):
            if not inputs:
                raise NotCalculable("no_table")
            if len(inputs) > MAX_TABLES:
                raise NotCalculable("table_too_large")
            recipe = await _recipe(work, shown)
            try:
                made: Calculated = await CALCULATE.run(
                    _calculations(context), context.open_access(None), recipe, inputs
                )
            except OutOfReach:
                raise AccessLost from None
    context.calculated(made)
    return Outcome(Handed("public", calculations=(NamedCalculation(work.place, made),)))


@contextmanager
def _told_why(context: Executing) -> Iterator[None]:
    """For the usage log: a revision may still do without this calculation."""
    try:
        yield
    except NotCalculable as failure:
        context.calculated(failure)
        raise


def _calculations(context: Executing) -> Calculations:
    if context.calculations is None:
        raise RuntimeError("this run of a Mission cannot read tables")
    return context.calculations


def _recipe_of_rule(work: Work) -> Recipe | None:
    """The one that the person approved for this task, with the rule of its emails (spec 045)."""
    rule = work.context.rule
    fixed = None if rule is None else rule.content.calculation
    return None if fixed is None else fixed.recipes.get(work.place)


def _is_right(recipe: Recipe, columns: Sequence[Sequence[Column]]) -> bool:
    """Whether the tables of now still take it; if not, no email leaves by itself."""
    try:
        check(recipe, columns)
    except RecipeRefused:
        return False
    return True


async def _recipe(work: Work, tables: Sequence[RecipeInput]) -> Recipe:
    """The operations of the model, once they are right: asked twice at most, whatever goes wrong,
    the second time with our words for what was refused."""
    meter, columns = work.context.meter, [one.columns for one in tables]
    fixed = _recipe_of_rule(work)
    if fixed is not None and _is_right(fixed, columns):
        return fixed
    problem: RecipeProblem | None = None
    failure: CallFailed | None = None
    for _ in range(RECIPE_ATTEMPTS):
        try:
            messages = recipe_messages(
                work.request, tables, today=work.context.now.date(), problem=problem
            )
        except ValueError:
            raise NotCalculable("table_too_large") from None
        try:
            if failure is not None:
                await meter.pause(failure, "prepare")
            recipe = await ask(work.model, meter, messages, Recipe)
        except CallFailed as failed:
            if failed.fatal:
                raise
            failure = failed
            continue
        failure = None
        if recipe is None:
            problem = "unreadable"
            continue
        try:
            check(recipe, columns)
        except RecipeRefused as refused:
            problem = refused.problem.kind
            continue
        title = "".join(c if c.isprintable() else " " for c in " ".join(recipe.title.split()))
        return recipe.model_copy(update={"title": title[:MAX_TASK_NAME].strip() or work.task.name})
    raise failure or NoUsableRecipe


async def write(work: Work) -> Outcome:
    """« Rédiger », from everything received; without anything, « not found » and no call."""
    async with work.places:
        return await _write(work)


async def _write(work: Work) -> Outcome:
    context, asked = work.context, work.request
    access = context.open_access(None)
    noted = [document for _, handed in work.given for document in handed.notes]
    known = {document.document_id for document in noted}
    found = [d for d in work.found.documents if d.document_id not in known]
    passages = await passages_of(access, Found(tuple(found)), max_characters=PASSAGES_BYTES)
    texts, calculations = work.texts, work.calculations
    names = [*(name for name, _ in texts), *work.missing]
    tables = of_calculations(calculations)
    given_ids = [d.document_id for d in (*noted, *passages, *tables)]
    origins = await _origins(context, access, given_ids)
    web_ids = _of_the_web(context, texts)
    outside_ids = _of_a_service(context, texts)

    def messages(material: Material) -> list[BaseMessage]:
        left = tuple(None for _ in work.missing)
        material = replace(material, texts=(*material.texts, *left))
        return write_messages(
            asked,
            names,
            material,
            calculations,
            origins=origins,
            web_ids=web_ids,
            outside_ids=outside_ids,
        )

    if noted or passages or texts or tables:
        draft = await WRITE.run(
            work.model,
            access,
            context.meter,
            documents=[*noted, *passages, *tables],
            texts=[text for _, text in texts],
            messages_of=messages,
            wanted=work.wanted,
            fixed_shares=context.fixed_shares,
        )
    else:
        draft = Draft(NOT_FOUND, [])
    text, claims = split_claims(draft.text)
    given = {short_id(p.chunk_id) for d in draft.documents for p in d.passages}
    used = _still_there(calculations, given)
    draft = replace(draft, text=with_sources(text, by_id(used)))
    result = await verify(access, draft)
    readable = {short_id(p.chunk_id) for d in result.documents for p in d.passages}
    kept = _still_there(used, readable)
    lost = given - readable | {one.id.lower() for one in used if one not in kept}
    whole = {document.document_id for document in noted if document.reading == "full"}
    return Outcome(
        Handed(await _label(context, found), text=to_keep(draft, result), calculations=tuple(kept)),
        readings=_readings(found, result.documents),
        answer=result.answer,
        truncated=result.truncated,
        left_out=draft.left_out,
        claims={item: ids - lost for item, ids in claims.items()},
        cut=frozenset(one for one in whole if _given(draft, one) == "partial"),
    )


def _given(draft: Draft, document_id: UUID) -> str | None:
    """How much of the notes of a document was given. The first of its entries tells it: those of
    the texts taken up come after, and say nothing of how it was read (`write_from`)."""
    return next((d.reading for d in draft.documents if d.document_id == document_id), None)


async def _origins(
    context: Executing, access: DocumentAccess, document_ids: Sequence[UUID]
) -> dict[UUID, str] | None:
    """Where each document comes from, once pages of the web, or something of a service, were read;
    None: nothing was."""
    pages = {} if context.web is None else context.web.pages
    outside = {} if context.outside is None else _origins_outside(context.outside)
    if not pages and not outside:
        return None
    others = [one for one in dict.fromkeys(document_ids) if one not in pages | outside]
    listed = (await access.list_documents(others)).documents if others else []
    added = {one.document_id: one.added_at for one in listed}
    return {
        one: organization_origin(when.date() if (when := added.get(one)) else None)
        for one in others
    } | {
        **{one: web_origin(page.site, page.read_at.date()) for one, page in pages.items()},
        **outside,
    }


def _origins_outside(outside: Outside) -> dict[UUID, str]:
    return {one: personal_origin(source) for one, source in outside.kept.items()} | {
        one: tool_origin(reply.server, reply.called_at.date())
        for one, reply in outside.replies.items()
    }


def _of_the_web(context: Executing, texts: Sequence[tuple[str, WrittenText]]) -> list[str]:
    """The ids that earlier texts cite, of pages."""
    if context.web is None:
        return []
    pages = {p.chunk_id for page in context.web.pages.values() for p in page_passages(page)}
    cited = dict.fromkeys(chunk for _, text in texts for chunk in text.sources)
    return [short_id(chunk) for chunk in cited if chunk in pages]


def _of_a_service(context: Executing, texts: Sequence[tuple[str, WrittenText]]) -> list[str]:
    """The same, of emails, events and answers."""
    if context.outside is None:
        return []
    cited = dict.fromkeys(chunk for _, text in texts for chunk in text.sources)
    return [short_id(chunk) for chunk in cited if context.outside.gave(chunk)]


def of_calculations(calculations: Sequence[NamedCalculation]) -> list[DocumentNotes]:
    """The documents that the calculations come from, as sources of the text: their first passage
    carries their rights, and only their name is given."""
    users: dict[UUID, list[str]] = {}
    first: dict[UUID, Passage] = {}
    for one in calculations:
        for passage in one.made.sources:
            users.setdefault(passage.document_id, []).append(one.id)
            first.setdefault(passage.document_id, passage)
    return [
        DocumentNotes(
            document_id,
            "full",
            first[document_id].document_name,
            lines=(USED_BY.format(ids=", ".join(ids)),),
            passages=(first[document_id],),
        )
        for document_id, ids in users.items()
    ]


def _still_there(
    calculations: Sequence[NamedCalculation], passages: Collection[str]
) -> list[NamedCalculation]:
    """Those of which every document is among `passages`, by the short id of its first one."""
    return [
        one
        for one in calculations
        if all(short_id(passage.chunk_id) in passages for passage in one.made.sources)
    ]


RUNNERS: Final[Mapping[str, Runner]] = MappingProxyType(
    {"search": search, "read": read, "table": table, "calculate": calculate, "write": write}
)


def _readings(
    given: Sequence[FoundDocument], read: Iterable[DocumentNotes]
) -> tuple[DocumentRead, ...]:
    """How each document of `given` was read."""
    bases = {document.document_id: document.knowledge_base_id for document in given}
    return tuple(
        DocumentRead(d.document_id, bases[d.document_id], d.reading)
        for d in read
        if d.document_id in bases
    )


async def _readable_texts(work: Work) -> list[tuple[str, str | None]]:
    """The texts received that may still serve now, each with the name of its task; None for one
    that owes something to a document out of reach."""
    if not work.texts:
        return []
    access = work.context.open_access(None)
    shown: list[tuple[str, str | None]] = []
    for name, text in work.texts:
        try:
            await read_again(access, text)
            shown.append((name, text.text))
        except AccessLost:
            shown.append((name, None))
    return shown


def _within(
    texts: Sequence[tuple[str, str | None]], room: int, wanted: frozenset[str]
) -> list[tuple[str, str | None]]:
    share = room // max(1, len(texts))
    return [
        (name, None if text is None else shortened(text, share, wanted)) for name, text in texts
    ]


async def _label(context: Executing, documents: Sequence[FoundDocument]) -> Label:
    """The label of what comes from `documents`: the strictest level of their bases now."""
    if not documents:
        return "public"
    levels = await context.levels()
    return strictest(
        "public" if is_web(d.knowledge_base_id) else label_of(levels.get(d.knowledge_base_id))
        for d in documents
    )
