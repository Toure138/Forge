"""Nothing is paid twice, and nothing long is lost (spec 034, T004 and T005; plan P4 and P5; FR-4,
FR-5; AC-3; constitution XI)."""

import threading

import pytest
from langchain_core.messages import BaseMessage

from app.agents.blocks.useful import useful_lines, words_of
from app.agents.mission import prompts
from tests.agents.bench import PASSAGE_ID, Bench, sent
from tests.agents.missions import approved, executing, run, writer, writings
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels


def readings(models: FakeModels) -> list[str]:
    return [sent(m) for m in models.received if m[0].content == prompts.READ_PROMPT]


@pytest.mark.parametrize("together", [True, False])
async def test_a_document_is_read_once_for_all_its_tasks(bench: Bench, together: bool) -> None:
    """AC-3: two tasks receive the same document at the same time: one reading, with what each of
    them asks and what is expected. Its two texts are written `together`, or the first one is over
    before the second one starts: it holds what was expected, so the second one is not paid."""
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Acme.pdf")
    plan = approved(
        ("search", ()),
        ("read", (0,)),
        ("read", (0,)),
        ("write", (1,)),
        ("write", (2,)),
        ("write", (3, 4)),
        bases=[world.contrats],
        items=["Le préavis"],
    )
    both = threading.Barrier(2, timeout=20)  # each call runs in a thread of its own

    def reply(messages: list[BaseMessage]) -> str:
        if together and messages[0].content == prompts.WRITE_PROMPT:
            both.wait()
        return writer(messages)

    models = FakeModels(default=reply)
    done, _ = await run(models, executing(bench, plan, parallel=3 if together else 1))
    (once,) = readings(models)
    assert "consigne-1" in once and "consigne-2" in once and "Le préavis" in once
    written = writings(models)
    assert len(written) == (2 if together else 1)
    assert all("Préavis : trois mois" in one for one in written)
    assert done.ending == "complete" and len(done.readings) == 1
    assert done.states[-1] == "avoided"  # each of them already answers what is expected


async def test_what_was_read_serves_with_the_rights_of_the_moment(bench: Bench) -> None:
    """AC-3: the right is lost between the two tasks: the second one has nothing."""
    world = bench.world
    world.add_kb_member(world.rh, world.carole, "reader")
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Contrat.pdf")
    world.indexed_document(world.rh, ["préavis salaire canari"], name="Paie.pdf")
    plan = approved(
        ("search", ()),
        ("read", (0,)),
        ("write", (1,)),
        ("read", (0, 2)),  # it receives a text: it comes after the first one
        ("write", (3,)),
        bases=[world.contrats, world.rh],
    )

    def reply(messages: list[BaseMessage]) -> str:
        if '<task name="T2">' in sent(messages) and messages[0].content == prompts.WRITE_PROMPT:
            bench.leave(world.rh)
        return writer(messages)

    models = FakeModels(default=reply)
    done, _ = await run(models, executing(bench, plan, world.contrats, world.rh))
    assert len(readings(models)) == 2  # one for each document
    last = writings(models)[-1]
    assert "Contrat.pdf" in last and "Paie.pdf" not in last
    assert [c.document_name for c in done.answer.citations] == ["Contrat.pdf"]


async def test_the_same_search_is_made_once(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    world = bench.world
    asked: list[str] = []
    embed = FakeEmbedder.embed_query

    def counted(self: FakeEmbedder, text: str) -> list[float]:
        asked.append(text)
        return embed(self, text)

    monkeypatch.setattr(FakeEmbedder, "embed_query", counted)
    world.add_kb_member(world.rh, world.carole, "reader")
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Contrat.pdf")
    world.indexed_document(world.rh, ["préavis salaire canari"], name="Paie.pdf")
    bases = [world.contrats, world.rh]
    plan = approved(("search", ()), ("write", (0,)), ("search", ()), ("write", (1, 2)), bases=bases)
    same = plan.tasks[2].model_copy(update={"instructions": plan.tasks[0].instructions})
    plan = plan.model_copy(update={"tasks": (*plan.tasks[:2], same, plan.tasks[3])})
    done, _ = await run(FakeModels(default=writer), executing(bench, plan, *bases, parallel=1))
    assert len(asked) == 1 and done.states == ("done",) * 4

    def reply(messages: list[BaseMessage]) -> str:
        if '<task name="T1">' in sent(messages):
            bench.leave(world.rh)
        return writer(messages)

    models = FakeModels(default=reply)
    await run(models, executing(bench, plan, *bases, parallel=1))
    assert "Paie.pdf" in writings(models)[0] and "Paie.pdf" not in writings(models)[-1]


async def test_what_is_too_long_keeps_the_numbers_asked_for(bench: Bench) -> None:
    """AC-3, FR-4: more notes than a call holds: the writer gets their beginning and what the task
    asks for, and the result says that a document was not taken whole."""
    world = bench.world
    for n in range(12):
        world.indexed_document(world.contrats, [f"préavis {n}"], name=f"Contrat {n}.pdf")
    plan = approved(
        ("search", ()),
        ("read", (0,)),
        ("write", (1,)),
        bases=[world.contrats],
        items=["Le montant de la pénalité de chaque contrat"],
    )
    first = plan.tasks[0].model_copy(update={"max_documents": 12})
    plan = plan.model_copy(update={"tasks": (first, *plan.tasks[1:])})

    def reply(messages: list[BaseMessage]) -> str:
        if messages[0].content != prompts.READ_PROMPT:
            return writer(messages)
        (found,) = set(PASSAGE_ID.findall(sent(messages)))
        name = sent(messages).split('<document name="')[1].split('"')[0]
        line = "Clause sans rapport avec la question, longue et banale"
        lines = [f"Résumé de {name}", *[f"{line} {'x' * 100}"] * 42]
        lines.append(f"Pénalités de {name} : 4 750 €")
        return "\n".join(f"{one} [{found}]" for one in lines)

    models = FakeModels(default=reply)
    done, _ = await run(models, executing(bench, plan))
    (given,) = writings(models)
    for n in range(12):
        assert f"Résumé de Contrat {n}.pdf" in given
        assert f"Pénalités de Contrat {n}.pdf : 4 750 €" in given
    assert "partial" in {one.reading for one in done.readings} and done.incomplete


async def test_a_text_taken_up_does_not_say_how_a_document_was_read(bench: Bench) -> None:
    """A text written again from the notes and from the first one: the document stays read whole,
    and the result is complete."""
    world = bench.world
    world.indexed_document(world.contrats, ["préavis de trois mois"], name="Contrat.pdf")
    shape = [("search", ()), ("read", (0,)), ("write", (1,)), ("write", (1, 2))]
    plan = approved(*shape, bases=[world.contrats])
    done, _ = await run(FakeModels(default=writer), executing(bench, plan, verifying=False))
    assert done.states == ("done",) * 4
    assert [one.reading for one in done.readings] == ["full"] and not done.incomplete


def test_the_useful_part_of_a_text() -> None:
    table = ["| Contrat | Pénalité |", "| --- | --- |"]
    rows = [f"| Contrat {n} | rien |" for n in range(40)]
    lines = ["Résumé.", *table, *rows, "| Zeta | pénalité 12 € |", "Fin."]
    kept = useful_lines(lines, 160, words_of("Quelles pénalités ?"))
    assert kept[:3] == ["Résumé.", *table] and "| Zeta | pénalité 12 € |" in kept
    assert useful_lines(lines, 10_000, frozenset()) == lines
