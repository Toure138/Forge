"""The emails of a Mission, prepared once its result is there (spec 041, plan P4; FR-3, FR-5 to
FR-7, FR-17; ADR-0034, point 1).

The model writes one subject and one text; `outgoing.batch` fills them, by rules, from the rows of a
calculation or for addresses that the person or a source wrote. It is asked twice at most, and told
what was wrong. Nothing leaves here: the batch waits for the person. That there is none never fails
the Mission, whose result is there; it says why.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.agents.blocks.ask_model import ask
from app.agents.blocks.limits import CallFailed, LimitReached
from app.agents.capabilities.labels import Label, may_leave, strictest
from app.agents.mission.calculations import as_passage, by_id
from app.agents.mission.context import Executing, NamedCalculation
from app.agents.mission.crew import Team
from app.agents.mission.prompts import emails_messages
from app.agents.mission.tasks import Outcome
from app.outgoing.addresses import written_in
from app.outgoing.batch import (
    MOST_SUBJECT,
    MOST_TEXT,
    Basis,
    Batch,
    FixedCalculation,
    FixedTable,
    Known,
    Rows,
    Template,
    filled,
)
from app.outgoing.rule import ApprovedRule, rows_of, same_calculation, written
from app.schemas.emails import BatchProblem, NoEmails

ATTEMPTS: Final = 2


class WriteEmails(BaseModel):
    """One subject and one text, completed by Forge for each recipient."""

    model_config = ConfigDict(extra="ignore")

    subject: str = Field(description=f"On one line, {MOST_SUBJECT} characters at most.")
    text: str = Field(description=f"Plain text, {MOST_TEXT} characters at most.")
    table: str | None = Field(
        default=None,
        description="The id of the calculation that has one row per recipient, for example C3.",
    )
    address_column: str | None = Field(
        default=None, description="With table: the name of its column that holds the address."
    )
    recipients: list[str] | None = Field(
        default=None, description="Without table: addresses copied from <addresses>."
    )


@dataclass(frozen=True)
class Written:
    """The result that the emails are about. `sources`: the passages it comes from; `label`: of all
    that made it."""

    text: str
    sources: tuple[UUID, ...]
    label: Label


async def prepared(
    team: Team, context: Executing, outcomes: Mapping[int, Outcome], result: Written
) -> Batch | NoEmails:
    calculations = _calculations(outcomes)
    owed = [result.label, *(outcomes[one.place].handed.label for one in calculations)]
    if not may_leave(strictest(owed), agreed=True):
        return "confidential"
    most = await context.emails()
    if most is None:
        return "closed"
    behind = {passage.chunk_id for one in calculations for passage in one.made.sources}
    passages = await _readable(context, (*result.sources, *behind))
    if passages is None:
        return "not_written"
    known = Known(
        request=context.request,
        passages=[passages[one] for one in result.sources],
        facts="\n".join([result.text, *map(as_passage, calculations), *passages.values()]),
        most=most,
    )
    found = None if context.rule is None else _by_rule(context.rule, calculations, most)
    if found is None:
        found = await _written(team, context, known, result.text, calculations)
    # The rights again: the model took its time, and this is about to be shown.
    if await _readable(context, tuple(passages)) is None or await context.emails() is None:
        return "closed"
    return found


def _by_rule(
    rule: ApprovedRule, calculations: Sequence[NamedCalculation], most: int
) -> Batch | NoEmails | None:
    """The text that the person approved, for the rows of now: no model writes nor chooses
    anything of it (spec 045, FR-4). None: the calculation is not the one that was approved."""
    content, one = rule.content, None
    if content.calculation is not None:
        place = content.calculation.place
        one = next((one for one in calculations if one.place == place), None)
        if one is None:
            return None
        if one.made.result.result.total > len(one.made.result.result.rows):
            return "too_many"
    template = Template(
        content.subject, content.text, content.recipients, address_column=content.address_column
    )
    basis = _basis(template, one, calculations)
    if basis is None or not same_calculation(content, basis):
        return None
    found = written(content, rows_of(basis), most)
    if isinstance(found, Batch):
        return replace(found, basis=basis, rule_id=rule.id) if found.emails else "no_recipient"
    return "too_many" if found == "too_many" else None


def _basis(
    template: Template,
    one: NamedCalculation | None,
    calculations: Sequence[NamedCalculation],
) -> Basis | None:
    """What a rule could be made of (spec 045, plan P2); None: a table without a base of its own,
    or too many rows."""
    if one is None:
        return Basis(subject=template.subject, text=template.text, recipients=template.recipients)
    made, rows = one.made, Rows.of(one.made.result)
    tables = [
        (table.knowledge_base_id, table)
        for table in made.calculation.tables
        if table.knowledge_base_id is not None
    ]
    names = {source.document_id: source.document_name for source in made.sources}
    bases = {source.knowledge_base_id for source in made.sources}
    if None in bases or rows.total > len(rows.rows):
        return None
    return Basis(
        subject=template.subject,
        text=template.text,
        address_column=template.address_column,
        rows=rows.rows,
        ambiguous=tuple(sorted(rows.ambiguous)),
        calculation=FixedCalculation(
            place=one.place,
            recipes={each.place: each.made.calculation.asked[-1].recipe for each in calculations},
            asked=made.calculation.asked,
            tables=tuple(
                FixedTable(
                    knowledge_base_id=base,
                    name=names[table.document_id],
                    sheet=table.sheet,
                )
                for base, table in tables
            ),
            columns=rows.columns,
            units=rows.units,
            steps=tuple(step.sentence for each in calculations for step in each.made.result.steps),
        ),
    )


async def _written(
    team: Team,
    context: Executing,
    known: Known,
    result: str,
    calculations: Sequence[NamedCalculation],
) -> Batch | NoEmails:
    addresses = list(written_in([known.request, *known.passages]).values())
    problem: BatchProblem | None = None
    failure: CallFailed | None = None
    model = team.model(team.crew.strong)
    for _ in range(ATTEMPTS):
        messages = emails_messages(known.request, result, calculations, addresses, problem=problem)
        try:
            if failure is not None:
                await context.meter.pause(failure, "prepare")
            answer = await ask(model, context.meter, messages, WriteEmails)
        except CallFailed as failed:
            if failed.fatal:
                break
            failure = failed
            continue
        except LimitReached:
            break
        failure = None
        found = "unreadable" if answer is None else _filled(answer, known, calculations)
        if isinstance(found, Batch):
            return found
        problem = found
    return problem if problem in ("too_many", "no_recipient") else "not_written"


def _filled(
    answer: WriteEmails, known: Known, calculations: Sequence[NamedCalculation]
) -> Batch | BatchProblem:
    rows = one = None
    name = (answer.table or "").strip().strip("[]").upper()
    if name:
        one = by_id(calculations).get(name)
        if one is None:
            return "unknown_table"
        rows = Rows.of(one.made.result)
    template = Template(
        subject=answer.subject,
        text=answer.text,
        recipients=tuple(answer.recipients or ()),
        rows=rows,
        address_column=answer.address_column or "",
    )
    found = filled(template, known)
    if not isinstance(found, Batch):
        return found
    if not found.emails:
        return "no_recipient"
    if one is None:  # only a list that the person wrote whole
        if found.aside or any(email.origin != "person" for email in found.emails):
            return found
        template = replace(template, recipients=tuple(email.to for email in found.emails))
    return replace(found, basis=_basis(template, one, calculations))


def _calculations(outcomes: Mapping[int, Outcome]) -> list[NamedCalculation]:
    """Those that the tasks made, each once: a text that received them does not count."""
    return [
        one
        for place in sorted(outcomes)
        if (handed := outcomes[place].handed).text is None
        for one in handed.calculations
        if one.place == place
    ]


async def _readable(context: Executing, wanted: Sequence[UUID]) -> dict[UUID, str] | None:
    """The passages, with the rights of the moment; None once one of them is lost."""
    ids = list(dict.fromkeys(wanted))
    found = await context.open_access(None).passages(ids) if ids else []
    by_chunk = {passage.chunk_id: passage.text for passage in found}
    return by_chunk if by_chunk.keys() == set(ids) else None
