"""The page of the browser copilot in the RAG agent (spec 042; plan P5, P6; FR-10 to FR-12; AC-7,
AC-8): beside the bases or alone, cited, and never searched with."""

from dataclasses import replace
from typing import Any

import pytest

from app.agents.rag.context import RagContext
from app.agents.rag.page import PAGE_DOCUMENT, PASSAGE_LENGTH, SharedPage, shared_page, split_page
from app.services.search import Passage
from tests.agents import make_passage
from tests.agents.test_rag_graph import Probe, RecordingModels, _graph, _input, _ref

TEXT = "Le plafond des achats sans devis est de 800 euros."


def page(*, alone: bool, text: str = TEXT) -> SharedPage:
    return shared_page(site="guide.example", title="Guide", text=text, alone=alone)


def context(probe: Probe, shared: SharedPage, **more: Any) -> RagContext:
    return replace(probe.context(**more), page=shared)


@pytest.mark.parametrize(
    "text",
    [
        "Court.",
        "Un paragraphe assez long pour compter. " * 200,
        "\n\n".join(f"Paragraphe {n}. " + "mot " * 90 for n in range(40)),
        "x" * 60_000,
        "é\u200b\n" * 9_000,
    ],
)
def test_split(text: str) -> None:
    pieces = split_page(text)
    assert "".join(pieces) == text
    assert all(0 < len(piece) <= PASSAGE_LENGTH for piece in pieces)
    assert len(pieces) <= 2 * len(text) // PASSAGE_LENGTH + 1


def test_split_ends_with_a_paragraph() -> None:
    first, second = "a" * 900, "b" * 900
    assert split_page(f"{first}\n\n{second}") == [f"{first}\n\n", second]


async def test_page_and_base_are_cited() -> None:
    """AC-7: each one with its number; only the extract of the page comes with its text apart."""
    base, shared = make_passage("Chez nous, le plafond est de 1 000 euros."), page(alone=False)
    [extract] = shared.passages
    models = RecordingModels(f"L'offre dit 800 {_ref(extract)}, la règle 1 000 {_ref(base)}.")
    probe = Probe([base])

    state = await _graph(models).ainvoke(_input(), context=context(probe, shared))

    assert state["outcome"] == "answered"
    assert state["answer"] == "L'offre dit 800 [1], la règle 1 000 [2]."
    assert [(c.n, c.chunk_id) for c in state["citations"]] == [(2, base.chunk_id)]
    assert [(e.n, e.text) for e in state["page_excerpts"]] == [(1, TEXT)]
    assert probe.asked == [[base.chunk_id]]  # a page has no right to check
    assert probe.queries == [None]


async def test_an_invented_citation_goes() -> None:
    shared = page(alone=False)
    [extract] = shared.passages
    models = RecordingModels(f"800 euros {_ref(extract)}, dit-on [deadbeef] [7].")

    state = await _graph(models).ainvoke(_input(), context=context(Probe([]), shared))

    assert (state["answer"], state["citations_removed"]) == ("800 euros [1], dit-on.", 2)


async def test_page_alone_searches_nothing() -> None:
    """No search, no vector, no step of a search, one call: even for a follow-up question, and when
    the model does not find."""
    shared, probe = page(alone=True), Probe([make_passage()])
    models = RecordingModels("[NOT_FOUND] La page ne le dit pas.")
    asked = {"question": "Et ensuite ?", "history": [("Bonjour", "Bonjour.")]}
    steps = []
    state: dict[str, Any] = {}
    async for mode, chunk in _graph(models).astream(
        asked, context=context(probe, shared), stream_mode=["custom", "values"]
    ):
        if mode == "custom":
            steps.append(chunk["data"]["name"])
        else:
            state = chunk

    assert steps == ["generation", "verification"]
    assert (probe.queries, probe.asked, len(models.calls)) == ([], [], 1)
    assert (state["outcome"], state["answer"]) == ("not_found", "La page ne le dit pas.")
    assert state["page_excerpts"] == []


async def test_a_draft_without_source_is_kept_and_said() -> None:
    """AC-8 (FR-11): a reply without any citation is shown, as `unsourced`, without any marker."""
    models = RecordingModels("Bonjour, je reviens vers vous [deadbeef] pour notre devis [3].")
    state = await _graph(models).ainvoke(
        _input("Rédige une relance."), context=context(Probe([]), page(alone=True))
    )
    assert state["outcome"] == "unsourced"
    assert state["answer"] == "Bonjour, je reviens vers vous pour notre devis."
    assert (state["citations"], state["page_excerpts"]) == ([], [])


async def test_an_empty_draft_stays_without_source() -> None:
    state = await _graph(RecordingModels(" [deadbeef] ")).ainvoke(
        _input(), context=context(Probe([]), page(alone=True))
    )
    assert (state["outcome"], state["answer"]) == ("no_source", "")


async def test_a_base_lost_meanwhile_shows_nothing() -> None:
    """The draft cites a passage of a base that the person can no longer read: it is not kept as a
    text without source."""
    base = make_passage("Le salaire est de 4 000 euros.")
    models = RecordingModels(f"Le salaire est de 4 000 euros {_ref(base)}.")
    state = await _graph(models).ainvoke(
        _input(), context=context(Probe([base], citable=set()), page(alone=False))
    )
    assert (state["outcome"], state["answer"]) == ("no_source", "")


async def test_without_page_no_source_still_empties() -> None:
    models = RecordingModels("Une réponse sans source.")
    state = await _graph(models).ainvoke(_input(), context=Probe([make_passage()]).context())
    assert (state["outcome"], state["answer"]) == ("no_source", "")
    assert "page_excerpts" not in state


async def test_absent_from_the_page() -> None:
    """With bases, « not found » searches them once more, as before; the first answer keeps the
    page's extracts out."""
    first, second = make_passage("un"), make_passage("Le délai est de dix jours.")
    models = RecordingModels(
        "[NOT_FOUND] Rien.", "délai de livraison", f"Dix jours {_ref(second)}."
    )
    probe = Probe([first], again=[first, second])

    state = await _graph(models).ainvoke(_input(), context=context(probe, page(alone=False)))

    assert (state["outcome"], state["answer"]) == ("answered", "Dix jours [1].")
    assert [c.chunk_id for c in state["citations"]] == [second.chunk_id]
    assert probe.queries == [None, "délai de livraison"]


def test_a_page_belongs_to_no_document() -> None:
    [extract] = page(alone=True).passages
    assert isinstance(extract, Passage)
    assert extract.document_id == PAGE_DOCUMENT and extract.knowledge_base_id is None
    [other] = page(alone=True).passages
    assert other.chunk_id != extract.chunk_id  # its ids are those of one run
