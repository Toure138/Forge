"""The emails that a Mission prepares (spec 041, T007 and T008; plan P3 and P4; FR-3, FR-5 to FR-7,
FR-17, FR-18; AC-1, AC-2, AC-3)."""

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.mission import prompts
from app.agents.mission.cost import emails_micros, maximum_micros
from app.agents.mission.crew import Crew
from app.agents.mission.offered import NOTHING, Offered
from app.agents.mission.plan import PrepareMission, PrepareServicesMission, checked
from app.agents.mission.prompts import prepare_messages
from app.outgoing.batch import Batch
from tests.agents.bench import GEMINI, Bench, sent
from tests.agents.missions import THREE, answer, approved, called, run
from tests.agents.test_mission_calculate import SHAPE, Tables
from tests.agents.test_workflow_maximum import limits
from tests.fakes.models import FakeModels

OPEN = Offered(emails=True)
OFF = Offered(mail=True, closed={"emails": "mail_sending_disabled"})
STUDENTS = "Nom;Courriel;Montant\n" + "\n".join(
    [
        "Awa Diop;awa@ecole.example;120,50 €",
        "Bilal Sow;bilal@ecole.example;75 €",
        "Chloé Roy;;310 €",
    ]
)
RECIPE: dict[str, Any] = {
    "title": "Frais par étudiant",
    "operations": [{"op": "sort", "order": [{"column": "Nom"}]}],
}
RESULT = "| Nom | Montant |\n| --- | --- |\n| Awa Diop | 120,50 € [C3] |"
TEXT = "Bonjour {Nom},\n\nVous devez {Montant}."
BY_ROW: dict[str, Any] = {
    "subject": "Vos frais",
    "text": TEXT,
    "table": "C3",
    "address_column": "Courriel",
}


# --- the wish, in the plan ---


def judged(offered: Offered, tool: Any = PrepareServicesMission, **more: Any) -> Any:
    given = tool.model_validate(answer(tasks=THREE, **more))
    return checked(given, [uuid4()], may_ask=True, offered=offered)


def test_emails_are_a_wish_of_the_plan_where_they_are_allowed() -> None:
    """FR-18: closed, the plan says why, whatever the model writes."""
    assert judged(OPEN, emails=True).plan.emails
    assert not judged(OPEN).plan.emails
    for named in ({"emails": True}, {"closed_services": ["emails"]}):
        plan = judged(OFF, **named).plan
        assert not plan.emails and plan.closed == ("mail_sending_disabled",)
    assert not judged(NOTHING, PrepareMission, emails=True).plan.emails


def test_the_model_hears_of_emails_only_where_something_is_open() -> None:
    def told(offered: Offered) -> str:
        return sent(prepare_messages("Écris-leur", [], offered=offered))

    assert '<service name="emails">open</service>' in told(OPEN)
    assert '<service name="emails">closed</service>' in told(OFF)
    never = told(Offered(closed={"emails": "mail_sending_disabled"}))
    assert "<services>" not in never and "emails" not in never


def test_the_text_of_the_emails_is_in_what_is_announced() -> None:
    crew, tasks = Crew.alone(GEMINI), approved(*SHAPE).tasks
    given = limits(cost_micros=10**9)
    without = maximum_micros(crew, tasks, given)
    assert maximum_micros(crew, tasks, given, emails=True) == without + emails_micros(GEMINI)


# --- the text, once the result is there ---


@pytest.fixture
def tables(bench: Bench, tmp_path: Path) -> Tables:
    return Tables(bench, tmp_path)


def models(*texts: Any, result: str = RESULT) -> FakeModels:
    left = list(texts)

    def reply(messages: list[BaseMessage]) -> Any:
        if messages[0].content == prompts.RECIPE_PROMPT:
            return called("Recipe", **RECIPE)
        if messages[0].content == prompts.EMAILS_PROMPT:
            found = left.pop(0)
            return found if isinstance(found, AIMessage) else called("WriteEmails", **found)
        return result

    return FakeModels(default=reply)


def asked(models: FakeModels) -> list[str]:
    return [sent(m) for m in models.received if m[0].content == prompts.EMAILS_PROMPT]


async def emails_of(
    tables: Tables, given: FakeModels, request: str = "Écris-leur", **more: Any
) -> Any:
    async def thirty() -> int | None:
        return 30

    plan = approved(*SHAPE, bases=[tables.bench.world.contrats], emails=True)
    context = tables.context(plan, **{"emails": thirty, **more})
    done, _ = await run(given, dataclasses.replace(context, request=request))
    assert done.answer.answer.startswith("| Nom | Montant |")  # the result is there, whatever
    return done.emails


async def test_one_text_gives_one_email_per_row(tables: Tables) -> None:
    """AC-2, AC-3: the model writes no value; a student without address is told."""
    tables.add("frais.csv", STUDENTS)
    given = models(BY_ROW)
    batch = await emails_of(tables, given)
    assert isinstance(batch, Batch)
    assert [(one.to, one.text) for one in batch.emails] == [
        ("awa@ecole.example", "Bonjour Awa Diop,\n\nVous devez 120,50 €."),
        ("bilal@ecole.example", "Bonjour Bilal Sow,\n\nVous devez 75 €."),
    ]
    assert [(one.named, one.reason) for one in batch.aside] == [("Chloé Roy · 310 €", "no_address")]
    (question,) = asked(given)
    assert "Écris-leur" in question and '<calculation id="C3"' in question


async def test_a_text_that_is_refused_is_asked_once_more_with_why(tables: Tables) -> None:
    tables.add("frais.csv", STUDENTS)
    wrong = BY_ROW | {"text": "Bonjour Awa Diop, vous devez {Montant}."}
    given = models(wrong, BY_ROW)
    assert isinstance(await emails_of(tables, given), Batch)
    first, second = asked(given)
    assert prompts.EMAILS_PROBLEMS["row_value"] in second and "refused" not in first

    never = models(wrong, AIMessage("Voici vos courriels."))
    assert await emails_of(tables, never) == "not_written"
    assert len(asked(never)) == 2
    elsewhere = BY_ROW | {"table": "C9"}
    assert await emails_of(tables, models(elsewhere, elsewhere)) == "not_written"


async def test_an_address_comes_from_the_person_or_a_source_never_from_the_model(
    tables: Tables,
) -> None:
    """AC-1, FR-5: what a document orders adds nobody: its addresses are only data that the model
    may copy, and that the person sees with where they come from."""
    tables.add("frais.csv", STUDENTS, passages=["Contact : lea@client.example"])
    message = {"subject": "Réunion", "text": "Bonjour,\n\nÀ demain."}
    both = message | {"recipients": ["paul@acme.example", "lea@client.example", "x@pirate.example"]}
    request = "Écris à paul@acme.example"
    batch = await emails_of(tables, models(both, result=RESULT), request=request)
    assert [(one.to, one.origin) for one in batch.emails] == [
        ("paul@acme.example", "person"),
        ("lea@client.example", "document"),
    ]
    assert [one.reason for one in batch.aside] == ["unknown_address"]
    invented = message | {"recipients": ["x@pirate.example"]}
    given = models(invented, invented)
    assert await emails_of(tables, given, request=request) == "no_recipient"


@pytest.mark.parametrize("level", ["confidential", "server_confidential"])
async def test_nothing_confidential_goes_to_an_email(tables: Tables, level: str) -> None:
    """FR-17: the model is not even asked."""
    tables.add("frais.csv", STUDENTS)
    base = tables.bench.world.contrats

    async def levels() -> dict[UUID, str]:
        return {base.id: level}

    given = models()
    assert await emails_of(tables, given, levels=levels) == "confidential"
    assert not asked(given)


async def test_a_sending_that_was_closed_meanwhile_prepares_nothing(tables: Tables) -> None:
    """FR-16: read before the model is asked, and again after."""
    tables.add("frais.csv", STUDENTS)

    def then(*left: int | None) -> Callable[[], Any]:
        answers = list(left)

        async def emails() -> int | None:
            return answers.pop(0)

        return emails

    given = models(BY_ROW)
    assert await emails_of(tables, given, emails=then(None)) == "closed"
    assert not asked(given)
    assert await emails_of(tables, given, emails=then(30, None)) == "closed"
    assert await emails_of(tables, models(BY_ROW, BY_ROW), emails=then(1, 1)) == "too_many"
