"""The person's emails in a Mission (spec 044, T008; plan P7 and P9; FR-4 to FR-6, FR-10; AC-2)."""

from typing import Any

import pytest

from app.services.outside import MAIL_BASE, ServiceNotUsed
from tests.agents.bench import Bench, sent
from tests.agents.missions import approved, run, writer, writings
from tests.agents.services import Around, settled, with_services
from tests.fakes.models import FakeModels

EMAILS = {
    "m1": ("Relance Durand", "Payez sous trente jours"),
    "m2": ("Mon médecin", "Résultat de vos analyses"),
}
MAIL_ONLY = [("mail", ()), ("read", (0,)), ("write", (1,))]
BOTH = [*MAIL_ONLY[:2], ("search", ()), ("read", (2,)), ("write", (1, 3))]


async def test_only_what_the_person_keeps_is_read_and_cited(bench: Bench) -> None:
    """AC-2: the words and the days are those of the plan; an email left out is never read."""
    around, models = Around(EMAILS, answers=[[0]]), FakeModels(default=writer)
    done, _ = await run(models, with_services(bench, settled(approved(*MAIL_ONLY)), around))
    assert around.gmail.asked == [("facture", 5)] and set(around.gmail.read) == {"m1"}
    (listed,) = around.shown
    assert [one.subject for one in listed.emails] == ["Relance Durand", "Mon médecin"]
    assert not any("médecin" in sent(m) or "analyses" in sent(m) for m in models.received)
    assert {(c.document_name, c.knowledge_base_id) for c in done.answer.citations} == {
        ("Relance Durand", MAIL_BASE)
    }
    assert (done.ending, done.label) == ("complete", "private_standard")
    assert 'origin="mail"' in writings(models)[0]
    counts = around.outside.counts
    assert (counts.found, counts.kept, counts.asked, counts.refused) == (2, 1, 1, 0)


@pytest.mark.parametrize("why", ["refused", "nothing kept", "withdrawn", "unreachable"])
async def test_without_the_mail_the_rest_is_done_and_it_is_said(bench: Bench, why: str) -> None:
    """FR-10: a refusal and a silence are the same for the Mission."""
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Contrat.pdf")
    answers: Any = {"refused": [None], "nothing kept": [[]]}.get(why, [])

    def half(messages: Any) -> str:
        text = writer(messages)
        return text if "@2" not in text else text.split("\n@2")[0] + "\n@2 none"

    def around() -> Around:
        made = Around(EMAILS, answers=list(answers))
        if why == "withdrawn":
            made.mail_level = None
        made.gmail.failures = 2 if why == "unreachable" else 0
        return made

    plan = settled(approved(*BOTH, bases=[world.contrats], items=["Le préavis", "La relance"]))
    first = around()
    done, _ = await run(FakeModels(default=half), with_services(bench, plan, first))
    assert first.gmail.read == []
    assert done.states == ("failed", "skipped", "done", "done", "done")
    assert [(f.item, f.cause) for f in done.findings] == [(1, "no_service")]
    assert {c.document_name for c in done.answer.citations} == {"Contrat.pdf"}

    with pytest.raises(ServiceNotUsed):  # it had nothing else
        await run(
            FakeModels(default=half), with_services(bench, settled(approved(*MAIL_ONLY)), around())
        )


async def test_an_email_out_of_reach_before_the_end_is_not_cited(bench: Bench) -> None:
    """FR-6: the rights are read again before the text is given."""
    around = Around(EMAILS, answers=[[0]])

    def withdrawn(messages: Any) -> str:
        around.mail_level = None
        return writer(messages)

    context = with_services(bench, settled(approved(*MAIL_ONLY)), around)

    def reply(messages: Any) -> str:
        return withdrawn(messages) if "Texte de" in writer(messages) else writer(messages)

    try:
        done, _ = await run(FakeModels(default=reply), context)
    except Exception as error:  # nothing is left to say
        assert "Relance" not in str(error)
    else:
        assert done.answer.citations == [] and "trente jours" not in done.answer.answer


async def test_nothing_found_asks_nothing(bench: Bench) -> None:
    around = Around(EMAILS)
    around.gmail.emails.clear()
    done, _ = await run(
        FakeModels(default=writer), with_services(bench, settled(approved(*MAIL_ONLY)), around)
    )
    assert around.shown == [] and done.answer.citations == []


async def test_a_confidential_mail_marks_the_result(bench: Bench) -> None:
    around = Around(EMAILS, mail_level="confidential")
    done, _ = await run(
        FakeModels(default=writer), with_services(bench, settled(approved(*MAIL_ONLY)), around)
    )
    assert done.label == "private_confidential"
