"""What a Mission holds of outside Forge, served like documents (spec 044, T006; plan P6; FR-4,
FR-6, FR-12, FR-14)."""

from uuid import uuid4

import pytest

from app.services.outside import MAIL_BASE, TOOL_BASE, OutsideAccess, ServiceNotUsed
from tests.agents.bench import Bench
from tests.agents.services import CALLED_AT, Around, FakeTools, found, silent, tool_of

EMAILS = {"m1": ("Relance", "Payez sous trente jours"), "m2": ("Privé", "Rien à voir")}


async def _alive() -> None:
    return None


async def test_only_the_emails_kept_can_be_read_with_the_rights_of_the_moment(
    bench: Bench,
) -> None:
    around = Around(EMAILS)
    access = OutsideAccess(around.outside, bench.access(bench.world.contrats))
    items, shown = await around.outside.emails("facture", CALLED_AT, 5)
    assert [one.subject for one in shown] == ["Relance", "Privé"] and around.gmail.read == []
    first, second = (one.email_id for one in shown)
    assert await access.read(first, max_characters=900) is None  # found is not agreed to

    (listed,) = await around.outside.keep("mail", [items[first]])
    assert around.gmail.read == ["m1"]
    assert (listed.knowledge_base_id, listed.name) == (MAIL_BASE, "Relance")
    assert listed.characters < 200  # its real length: the budget of the run is not spent for less
    text = await access.read(first, max_characters=900)
    assert text is not None and "trente jours" in text.passages[-1].text
    assert text.passages[0].knowledge_base_id == MAIL_BASE
    assert await access.read(second, max_characters=900) is None

    ids = [passage.chunk_id for passage in text.passages]
    assert await access.still_citable(ids) == set(ids)
    assert (await access.list_documents([first, second])).documents[0].document_id == first
    around.mail_level = None  # withdrawn while the Mission runs
    assert await access.still_citable(ids) == set() == set(await access.passages(ids))
    assert await access.read(first, max_characters=900) is None
    assert (await access.list_documents([first])).documents == []
    with pytest.raises(ServiceNotUsed):
        await around.outside.emails("facture", CALLED_AT, 5)


async def test_a_mailbox_that_does_not_answer_is_asked_twice(bench: Bench) -> None:
    around = Around(EMAILS)
    around.gmail.failures = 1
    assert len((await around.outside.emails("", CALLED_AT, 1))[1]) == 1
    around.gmail.failures = 2
    with pytest.raises(ServiceNotUsed):
        await around.outside.emails("", CALLED_AT, 1)


async def test_the_answers_of_a_tool_are_read_and_cited_like_documents(bench: Bench) -> None:
    """Each call is sent once; one that fails keeps its place, without any effect on the others."""
    world = bench.world
    document = world.indexed_document(world.contrats, ["préavis"], name="Bail.pdf")

    def answer(arguments):
        if arguments["client"] == "B":
            return silent(arguments)
        return found("x" * 40_000 if arguments["client"] == "C" else "Trois commandes")

    around = Around(tools=FakeTools(answer))
    calls = [f'{{"client":"{one}"}}' for one in "ABC"]
    replies = await around.outside.call(tool_of(), "standard", calls, check=_alive)
    assert [one["client"] for one in around.tools.sent] == ["A", "B", "C"]
    assert [(one.failed, one.is_cut) for one in replies] == [
        (False, False),
        (True, False),
        (False, True),
    ]
    assert "a peut-être eu un effet" in replies[1].text
    assert (around.outside.counts.calls, around.outside.counts.failed) == (3, 1)

    access = OutsideAccess(around.outside, bench.access(world.contrats))
    text = await access.read(replies[0].id, max_characters=900)
    assert text is not None and text.name == "Gestion · read_orders"
    assert text.passages[0].knowledge_base_id == TOOL_BASE
    ids = [replies[0].passages[0].chunk_id, document.chunks[0], uuid4()]
    assert await access.still_citable(ids) == set(ids[:2])
    assert [p.chunk_id for p in await access.passages(ids)] == ids[:2]
    listed = (await access.list_documents([replies[2].id, document.id])).documents
    assert {one.document_id for one in listed} == {replies[2].id, document.id}

    with pytest.raises(ServiceNotUsed):  # no call gave anything
        await around.outside.call(tool_of(), "standard", calls[1:2], check=_alive)
