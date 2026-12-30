"""The mail, the calendar and an external tool in a Mission (spec 044, plan P7 and P8; FR-4 to
FR-10; ADR-0033).

Of the mail and the calendar, the person sees what was found and keeps what they want: nothing of
the rest is ever read. Their words and their dates come from the approved plan, never from a model
that has read something.

A call to a tool leaves Forge. Its arguments are written in the plan, or by a model from what the
task receives; `may_call` then says whether they go, are shown to the person first, or never leave.
What the person agreed to is what is sent, with the rights of that moment.

Refused, without an answer or not available, the task fails and the others go on (FR-10).
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import timedelta
from types import MappingProxyType
from typing import Final

from langchain_core.messages import BaseMessage

from app.agents.blocks.ask_model import ask
from app.agents.blocks.limits import CallFailed
from app.agents.blocks.search import Found, FoundDocument, passages_of
from app.agents.blocks.write import PASSAGES_BYTES, AccessLost, Gathered, Material, gathered
from app.agents.capabilities.labels import Call, label_of, may_call
from app.agents.capabilities.registry import (
    CALENDAR,
    CALLS_ATTEMPTS,
    CALLS_BYTES,
    MAIL,
    TOOL,
)
from app.agents.mission.context import Executing, Handed, Listed
from app.agents.mission.offered import OfferedTool
from app.agents.mission.prompts import calls_messages, tool_shown
from app.agents.mission.tasks import Outcome, Runner, Work, of_calculations
from app.agents.mission.web import ALL_RUNNERS as WITH_THE_WEB
from app.schemas.missions import MissionTool
from app.services.outside import CALENDAR_BASE, MAIL_BASE, TOOL_BASE, Outside, ServiceNotUsed
from app.services.personal_access import FoundItem, PersonalSource
from app.tool_servers.arguments import CallsProblem, ProposedCalls, checked_calls


def _outside(context: Executing) -> Outside:
    if context.outside is None:
        raise ServiceNotUsed
    return context.outside


async def mail(work: Work) -> Outcome:
    """« Chercher dans mes courriels »."""
    outside, task = _outside(work.context), work.task
    since = work.context.now - timedelta(days=task.recent_days or 0)
    async with work.places:
        await work.context.meter.check()
        found, emails = await MAIL.run(outside, task.words or "", since, _most(work))
    shown = Listed("mail", emails=tuple(emails))
    return await _kept(work, "mail", [found[one.email_id] for one in emails], shown)


async def calendar(work: Work) -> Outcome:
    """« Consulter mon agenda »."""
    outside, task, now = _outside(work.context), work.task, work.context.now
    if task.period is None:
        raise ServiceNotUsed
    async with work.places:
        await work.context.meter.check()
        found, events = await CALENDAR.run(outside, task.words or "", task.period, now, _most(work))
    shown = Listed("calendar", events=tuple(events))
    return await _kept(work, "calendar", [found[one.event_id] for one in events], shown)


def _most(work: Work) -> int:
    asked = work.task.max_documents or work.documents
    if work.documents < asked:
        work.on_limits(["documents"])
    return min(asked, work.documents)


async def _kept(
    work: Work, source: PersonalSource, items: Sequence[FoundItem], shown: Listed
) -> Outcome:
    """Those that the person keeps of the list; without any found, they are asked nothing."""
    outside, base = _outside(work.context), MAIL_BASE if source == "mail" else CALENDAR_BASE
    if not items:
        return Outcome(Handed("public", found=Found(())))
    chosen = await _approved(work, shown)
    async with work.places:
        await work.context.meter.check()
        kept = await outside.keep(source, [items[n] for n in chosen])
    label = label_of((await work.context.levels()).get(base))
    documents = [FoundDocument(one.document_id, base, one.characters, ()) for one in kept]
    return Outcome(Handed(label, found=Found(tuple(documents))))


async def _approved(work: Work, shown: Listed) -> list[int]:
    """The positions that the person keeps. A refusal and a silence are the same."""
    counts = _outside(work.context).counts
    counts.asked += 1
    kept = await work.context.approve(shown)
    chosen = sorted(n for n in kept or () if 0 <= n < shown.lines)
    if not chosen:
        counts.refused += 1
        raise ServiceNotUsed
    return chosen


async def tool(work: Work) -> Outcome:
    """« Appeler un outil »."""
    outside, planned = _outside(work.context), work.task.tool
    if planned is None:
        raise ServiceNotUsed
    level = await outside.tools.level(planned)
    most, given = _most(work), None
    calls = list(planned.calls)
    if not calls:
        async with work.places:
            calls, given = await _written(work, outside, planned, most)
    calls = calls[:most]
    if not calls:
        raise ServiceNotUsed

    counts = outside.counts

    async def rule() -> Call:
        said = may_call(
            await work.label_now(),
            action=planned.kind == "action",
            confidential_server=level == "confidential",
        )
        if said == "refused":
            counts.refused += 1
            counts.not_sent += len(calls)
            raise ServiceNotUsed
        return said

    said = await rule()
    if said == "asks":
        shown = Listed("calls", tool=planned.model_copy(update={"calls": tuple(calls)}))
        try:
            chosen = await _approved(work, shown)
        except ServiceNotUsed:
            counts.not_sent += len(calls)
            raise
        counts.not_sent += len(calls) - len(chosen)
        calls = [calls[n] for n in chosen]
        await rule()  # a level may have gone up while the person was reading
    if given is not None:  # what they were written from is still this person's to read
        await _still_theirs(work, given)
    async with work.places:
        replies = await TOOL.run(outside, planned, level, calls, check=work.context.meter.check)
    documents = [FoundDocument(one.id, TOOL_BASE, one.characters, ()) for one in replies]
    label = label_of("server_confidential" if level == "confidential" else "standard")
    return Outcome(Handed(label, found=Found(tuple(documents))))


async def _written(
    work: Work, outside: Outside, planned: MissionTool, most: int
) -> tuple[list[str], Gathered | None]:
    """The calls that the model writes from what the task receives, once they follow the schema of
    the tool: asked twice at most. With what they were written from."""
    context, access = work.context, work.context.open_access(None)
    description, schema = await outside.tools.schema(planned)
    described = replace(OfferedTool.of(planned), description=description, schema=schema)
    shown = tool_shown(described)
    noted = [document for _, handed in work.given for document in handed.notes]
    known = {document.document_id for document in noted}
    found = tuple(d for d in work.found.documents if d.document_id not in known)
    passages = await passages_of(access, Found(found), max_characters=PASSAGES_BYTES)
    texts, calculations = work.texts, work.calculations
    names = [*(name for name, _ in texts), *work.missing]
    problem: CallsProblem | None = None
    failure: CallFailed | None = None

    def messages(material: Material) -> list[BaseMessage]:
        left = tuple(None for _ in work.missing)
        return calls_messages(
            work.request,
            shown,
            names,
            Material(material.documents, (*material.texts, *left)),
            calculations,
            most=most,
            today=context.now.date(),
            problem=problem,
        )

    for _ in range(CALLS_ATTEMPTS):
        given = await gathered(
            access,
            [*noted, *passages, *of_calculations(calculations)],
            [text for _, text in texts],
            messages,
            work.wanted,
            most=CALLS_BYTES,
        )
        if given.material is None:  # nothing to write them from
            return [], None
        try:
            if failure is not None:
                await context.meter.pause(failure, "prepare")
            answer = await ask(work.model, context.meter, messages(given.material), ProposedCalls)
        except CallFailed as failed:
            if failed.fatal:
                raise
            failure = failed
            continue
        failure = None
        if answer is None:
            problem = "unreadable"
            continue
        calls = checked_calls(answer.calls or [], schema, most)
        if isinstance(calls, list):
            return calls, given
        problem = calls
    raise failure or ServiceNotUsed


async def _still_theirs(work: Work, given: Gathered) -> None:
    """`AccessLost` once a document that the arguments may owe something to is out of reach."""
    wanted = {chunk_id for document in given.documents for chunk_id in document.to_check}
    wanted |= {chunk_id for text in given.used for chunk_id in (*text.sources, *text.supports)}
    if wanted and not wanted <= await work.context.open_access(None).still_citable(list(wanted)):
        raise AccessLost


ALL_RUNNERS: Final[Mapping[str, Runner]] = MappingProxyType(
    {**WITH_THE_WEB, MAIL.name: mail, CALENDAR.name: calendar, TOOL.name: tool}
)
