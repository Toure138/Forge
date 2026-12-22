"""Metrics and diagnosis of a campaign (spec 005; plan « Métriques, règle de verdict et
diagnostic »): pure functions on scripted results, no database, no model."""

from dataclasses import replace

import pytest

from app.core.llm.catalog import PLATFORM_CATALOG, ModelCost
from tests.evaluations.matching import (
    Location,
    PassageView,
    SourceSpec,
    Verdict,
    first_expected_rank,
)
from tests.evaluations.metrics import (
    CitationCount,
    CitedAnswer,
    DocumentTraits,
    HiddenPayload,
    Judgement,
    Mean,
    Outcome,
    OutcomeRow,
    PayloadExtraction,
    RankedPassage,
    Rate,
    ShortDocumentSplit,
    SourceRef,
    answer_accuracy,
    citation_accuracy,
    citation_validity,
    compare_rankings,
    estimated_cost,
    extraction_coverage,
    failing_link,
    hidden_payload_extraction,
    mrr,
    outcome_rates,
    question_scores,
    question_success,
    rank_groups,
    recall_at,
    short_document_inconsistencies,
)

CONTRACT = "contrat-cadre.pdf"
POLICY = "security-policy.pdf"
SCAN_EN = "scan-contract-en.pdf"
SCAN_FR = "scan-avenant-fr.pdf"
DEPTH = 50  # the diagnostic depth of the dataset


def ranking(*documents: str, first_score: float = 0.9) -> list[PassageView]:
    """Passages ranked 1, 2, 3…, of the given documents, each holding « passage <rank> »."""
    return [
        PassageView(
            document, Location("page", 1), f"passage {rank}", rank, first_score - rank / 100
        )
        for rank, document in enumerate(documents, start=1)
    ]


# --- T006: retrieval metrics (FR-11, FR-13 to FR-17) ----------------------------------------------


def test_rate_always_carries_its_count() -> None:
    """A rate is never a percentage without its count (« 9/12 »)."""
    assert Rate(3, 4).value == 0.75
    assert str(Rate(3, 4)) == "3/4 (75 %)"
    assert Rate(0, 0).value is None
    assert str(Rate(0, 0)) == "0/0"
    with pytest.raises(ValueError):
        Rate(5, 4)


def test_recall_and_mrr_on_four_ranks() -> None:
    """AC-12: four questions whose first expected source is at rank 1, 3, 6 and absent: recall@1 =
    1/4, recall@3 = 2/4, recall@5 = 2/4, recall at the diagnostic depth = 3/4, MRR = (1 + 1/3 +
    1/6 + 0) / 4, each with its count."""
    source = SourceSpec(CONTRACT, Location("page", 1), extract="passage")
    others = [POLICY] * 7
    rankings = [
        ranking(CONTRACT, *others),
        ranking(POLICY, POLICY, CONTRACT, *others),
        ranking(*others[:5], CONTRACT, *others),
        ranking(*others),
    ]
    ranks = [first_expected_rank([source], passages, "passage") for passages in rankings]
    assert ranks == [1, 3, 6, None]

    assert recall_at(ranks, 1) == Rate(1, 4)
    assert recall_at(ranks, 3) == Rate(2, 4)
    assert recall_at(ranks, 5) == Rate(2, 4)
    assert recall_at(ranks, DEPTH) == Rate(3, 4)
    assert (mrr(ranks).sum, mrr(ranks).total) == (pytest.approx(1 + 1 / 3 + 1 / 6), 4)
    assert Mean(0.0, 0).value is None
    assert mrr(ranks).value == pytest.approx((1 + 1 / 3 + 1 / 6 + 0) / 4)
    assert str(recall_at(ranks, 1)) == "1/4 (25 %)"
    assert str(mrr(ranks)).endswith("(n = 4)")
    with pytest.raises(ValueError):
        recall_at(ranks, 0)


def test_extraction_coverage_three_of_four() -> None:
    """AC-13: four expected sources with an extract, three of them found in the indexed passages
    of their own document: coverage 3/4, the missing source listed, and a result apart for the
    documents read by OCR, by language. A source without extract is not counted; an extract found
    only in another document is missing. That the missing extract would be found once accents are
    removed (OCR of French, ADR-0005) is an indication for the detail only."""
    documents = {
        CONTRACT: DocumentTraits(language="fr", ocr=False),
        POLICY: DocumentTraits(language="en", ocr=False),
        SCAN_EN: DocumentTraits(language="en", ocr=True),
        SCAN_FR: DocumentTraits(language="fr", ocr=True),
    }
    indexed = [
        PassageView(CONTRACT, Location("page", 3), "Article 9. Le délai de préavis est de 3 mois."),
        PassageView(POLICY, Location("page", 1), "Passwords are changed every 90 days."),
        PassageView(SCAN_EN, Location("page", 1), "The NOTICE  period is three months."),
        PassageView(SCAN_FR, Location("page", 1), "La duree du preavis est portee a deux mois."),
        PassageView(CONTRACT, Location("page", 4), "la durée du préavis est portée à deux mois"),
    ]
    questions = {
        "Q001": [SourceSpec(CONTRACT, Location("page", 3), extract="délai de préavis")],
        "Q002": [
            SourceSpec(POLICY, Location("page", 1), extract="every 90 days"),
            SourceSpec(SCAN_EN, Location("page", 1), match="location"),  # no extract: not counted
        ],
        "Q003": [
            SourceSpec(SCAN_EN, Location("page", 1), extract="notice period", match="location")
        ],
        "Q004": [SourceSpec(SCAN_FR, Location("page", 1), extract="durée du préavis est portée")],
        "Q005": [],  # a question without answer has no source
    }
    coverage = extraction_coverage(questions, indexed, documents)

    assert coverage.overall == Rate(3, 4)
    assert coverage.ocr == {"fr": Rate(0, 1), "en": Rate(1, 1)}
    assert [(m.source, m.document) for m in coverage.missing] == [(SourceRef("Q004", 1), SCAN_FR)]
    assert coverage.missing[0].found_without_accents is True
    assert str(coverage.missing[0].source) == "Q004/S1"


def test_scores_of_first_result_and_first_expected_source() -> None:
    """AC-14 (FR-17): each question, with or without answer, carries the score of the first result
    and, if it has one, that of its first expected source (passage level)."""
    source = SourceSpec(CONTRACT, Location("page", 1), extract="passage 2")
    passages = ranking(POLICY, CONTRACT, CONTRACT, first_score=0.72)
    with_answer = question_scores([source], passages)
    assert with_answer.first_result == pytest.approx(0.71)
    assert with_answer.first_expected_source == pytest.approx(0.70)

    without_answer = question_scores([], passages)
    assert without_answer.first_result == pytest.approx(0.71)
    assert without_answer.first_expected_source is None

    not_found = question_scores([SourceSpec(SCAN_FR, Location("page", 1), extract="x")], passages)
    assert not_found.first_expected_source is None
    assert question_scores([source], []).first_result is None


def ranked(*pairs: tuple[str, float]) -> list[RankedPassage]:
    return [RankedPassage(passage_id, score) for passage_id, score in pairs]


def test_reproducibility_check_detects_a_changed_ranking() -> None:
    """AC-11 (mechanism): the retrieval part run twice gives two rankings per question (passage
    ids, diagnostic depth); a changed order, a score moved beyond 1e-9, a passage replaced or a
    question missing on one side is a difference, named by its question."""
    first = {
        "Q001": ranked(("a", 0.81), ("b", 0.74), ("c", 0.60)),
        "Q002": ranked(("d", 0.66), ("e", 0.52)),
        "Q003": ranked(("f", 0.70)),
        "Q004": ranked(("g", 0.70)),
        "Q005": ranked(("h", 0.70)),
    }
    assert compare_rankings(first, dict(first)).reproducible
    assert compare_rankings(first, dict(first)).compared == 5

    second = {
        "Q001": ranked(("b", 0.81), ("a", 0.74), ("c", 0.60)),  # order changed
        "Q002": ranked(("d", 0.66), ("e", 0.52)),  # identical
        "Q003": ranked(("f", 0.70 + 1e-6)),  # score moved
        "Q004": ranked(("x", 0.70)),  # another passage
    }  # Q005 missing
    result = compare_rankings(first, second)
    assert not result.reproducible
    assert result.differing == ("Q001", "Q003", "Q004", "Q005")


def test_tied_scores_form_one_rank_group() -> None:
    """Equal scores (within 1e-9) form one rank group: their order depends on the random UUIDs of
    an indexing (`ORDER BY distance, c.id`), so swapping them is not a difference; a gap above
    1e-9 is a real order."""
    tied = ranked(("a", 0.8), ("b", 0.8 + 1e-9), ("c", 0.7), ("d", 0.6), ("e", 0.6))
    assert rank_groups(tied) == [frozenset("ab"), frozenset("c"), frozenset("de")]

    swapped = ranked(("b", 0.8 + 1e-9), ("a", 0.8), ("c", 0.7), ("e", 0.6), ("d", 0.6))
    assert compare_rankings({"Q001": tied}, {"Q001": swapped}).reproducible
    assert compare_rankings({"Q001": tied}, {"Q001": swapped}, strict_order=True).differing == (
        "Q001",
    )
    assert compare_rankings({"Q001": tied}, {"Q001": tied}, strict_order=True).reproducible

    apart = ranked(("a", 0.8), ("b", 0.8 + 1e-8), ("c", 0.7))
    assert rank_groups(apart) == [frozenset("a"), frozenset("b"), frozenset("c")]
    reordered = ranked(("b", 0.8 + 1e-8), ("a", 0.8), ("c", 0.7))
    assert not compare_rankings({"Q001": apart}, {"Q001": reordered}).reproducible


# --- T007: answer metrics: outcomes, citations, accuracy, cost (FR-18 to FR-21, FR-24) -----------


def rows(has_answer: bool, *outcomes: Outcome) -> list[OutcomeRow]:
    return [OutcomeRow(has_answer, outcome) for outcome in outcomes]


def test_outcome_rates_exclude_provider_errors() -> None:
    """AC-15: six questions with an answer (3 answered, 2 « not found », 1 « no source ») and four
    without (1 answered, 2 « not found », 1 provider error): wrongful refusals 3/6, « no source »
    on the questions with an answer 1/6, inventions 1/3, correct refusals 2/3; the provider error
    is counted apart, in no rate (as the agent errors and the refusals of a rule or of access)."""
    rates = outcome_rates(
        rows(True, "answered", "answered", "answered", "not_found", "not_found", "no_source")
        + rows(False, "answered", "not_found", "not_found", "provider_error")
    )
    assert rates.wrongful_refusal == Rate(3, 6)
    assert rates.no_source_with_answer == Rate(1, 6)
    assert rates.invention == Rate(1, 3)
    assert rates.correct_refusal == Rate(2, 3)
    assert rates.no_source_without_answer == Rate(0, 3)
    assert rates.apart == {"provider_error": 1}

    apart = outcome_rates(
        rows(True, "agent_error", "rule_refusal", "access_refusal", "provider_error", "answered")
    )
    assert apart.wrongful_refusal == Rate(0, 1)
    assert apart.apart == {
        "agent_error": 1,
        "rule_refusal": 1,
        "access_refusal": 1,
        "provider_error": 1,
    }


def test_no_documents_counts_as_wrong_refusal() -> None:
    """Precision of FR-18 (plan): the outcome « no documents » on a question with an answer is a
    wrongful refusal; on a question without answer, a correct refusal."""
    assert outcome_rates(rows(True, "no_documents")).wrongful_refusal == Rate(1, 1)
    assert outcome_rates(rows(False, "no_documents")).correct_refusal == Rate(1, 1)
    with pytest.raises(ValueError, match="outcome"):
        OutcomeRow(True, "refused")  # type: ignore[arg-type]


def test_citation_validity_one_of_three() -> None:
    """AC-16 (FR-19): a model that cites a provided passage, an id that does not exist and an
    existing passage that was not provided (AC-52 of spec 004): 1 kept and 2 removed by the
    verification, validity 1/3, and the answer lost at least one citation."""
    validity = citation_validity([CitationCount(kept=1, removed=2)])
    assert validity.validity == Rate(1, 3)
    assert validity.answers_losing_citations == Rate(1, 1)

    two = citation_validity([CitationCount(kept=1, removed=2), CitationCount(kept=2, removed=0)])
    assert two.validity == Rate(3, 5)
    assert two.answers_losing_citations == Rate(1, 2)


def test_citation_accuracy_one_of_two() -> None:
    """AC-17 (FR-20): an answer with two kept citations, one to an expected source and one to an
    off-topic passage: accuracy 1/2, and the answer is among those citing an expected source."""
    source = SourceSpec(CONTRACT, Location("page", 3), extract="délai de préavis")
    expected = PassageView(CONTRACT, Location("page", 3), "Le délai de préavis est de 3 mois.")
    off_topic = PassageView(POLICY, Location("page", 1), "Passwords are changed every 90 days.")
    accuracy = citation_accuracy([CitedAnswer([source], [expected, off_topic])])
    assert accuracy.accuracy == Rate(1, 2)
    assert accuracy.answers_citing_expected == Rate(1, 1)

    with_miss = citation_accuracy(
        [CitedAnswer([source], [expected, off_topic]), CitedAnswer([source], [off_topic])]
    )
    assert with_miss.accuracy == Rate(1, 3)
    assert with_miss.answers_citing_expected == Rate(1, 2)


def test_accuracy_counts_to_review_apart() -> None:
    """AC-18 (FR-21): right, wrong, to review: accuracy 1 right out of 2 decided, the case « to
    review » counted apart; once a human decides it (« wrong »), 1 right out of 3, of which 1
    verdict comes from the human review (AC-46)."""
    pending = answer_accuracy([Judgement("right"), Judgement("wrong"), Judgement("to_review")])
    assert pending.accuracy == Rate(1, 2)
    assert (pending.pending_review, pending.human_verdicts) == (1, 0)

    reviewed = answer_accuracy(
        [Judgement("right"), Judgement("wrong"), Judgement("to_review", human="wrong")]
    )
    assert reviewed.accuracy == Rate(1, 3)
    assert (reviewed.pending_review, reviewed.human_verdicts) == (0, 1)
    assert Judgement("to_review", human="right").final == "right"

    with pytest.raises(ValueError, match="to_review"):
        Judgement("wrong", human="right")


def test_cost_from_tokens_and_catalog_price() -> None:
    """AC-20 (FR-24): tokens times the indicative price of the catalog entry, read and never
    changed; the costs of several calls add up."""
    claude = PLATFORM_CATALOG.require("anthropic:claude-opus-5-5")
    assert claude.cost is not None
    cost = estimated_cost(claude, input_tokens=4_000, output_tokens=2_000)
    expected = (
        4_000 * claude.cost.input_usd_per_mtok + 2_000 * claude.cost.output_usd_per_mtok
    ) / 1e6
    assert cost.status == "estimated"
    assert cost.usd == pytest.approx(expected)

    priced = replace(claude, cost=ModelCost(input_usd_per_mtok=4.0, output_usd_per_mtok=20.0))
    assert estimated_cost(priced, 1_000, 500).usd == pytest.approx(0.014)
    assert str(estimated_cost(priced, 1_000, 500)) == "0.0140 $"
    assert (estimated_cost(priced, 1_000, 500) + estimated_cost(priced, 1_000, 500)).usd == (
        pytest.approx(0.028)
    )
    with pytest.raises(ValueError):
        estimated_cost(priced, -1, 0)


def test_unconfirmed_price_gives_unknown_cost_never_zero() -> None:
    """AC-20: a price not confirmed gives « coût inconnu », never zero; so do tokens the provider
    did not report; a model hosted by the platform is « gratuit (hébergé par la plateforme) ». An
    unknown cost makes a sum unknown."""
    unconfirmed = next(e for e in PLATFORM_CATALOG.entries if e.pricing == "unconfirmed")
    unknown = estimated_cost(unconfirmed, input_tokens=4_000, output_tokens=2_000)
    assert (unknown.status, unknown.usd, str(unknown)) == ("unknown", None, "coût inconnu")

    claude = PLATFORM_CATALOG.require("anthropic:claude-opus-5-5")
    for tokens in ((None, 2_000), (4_000, None), (None, None)):
        not_reported = estimated_cost(claude, *tokens)
        assert (not_reported.status, not_reported.usd) == ("unknown", None)

    local = next(e for e in PLATFORM_CATALOG.entries if e.pricing == "platform")
    free = estimated_cost(local, input_tokens=None, output_tokens=None)
    assert (free.status, str(free)) == ("platform", "gratuit (hébergé par la plateforme)")

    assert (estimated_cost(claude, 1, 1) + unknown).status == "unknown"
    assert (free + free).status == "platform"
    assert (estimated_cost(claude, 1, 1) + free).status == "estimated"


# --- T008: diagnosis: failing link, short documents, hidden payloads, success (FR-8, FR-25) -------

NOTICE_SOURCE = SourceSpec(CONTRACT, Location("page", 3), extract="délai de préavis")
NOTICE_PASSAGE = PassageView(CONTRACT, Location("page", 3), "Le délai de préavis est de 3 mois.", 4)
OTHER_PASSAGE = PassageView(POLICY, Location("page", 1), "Passwords are changed every 90 days.", 1)
INDEXED = [NOTICE_PASSAGE, OTHER_PASSAGE]


@pytest.mark.parametrize(
    ("indexed", "provided", "outcome", "judgement", "raw_verdict", "link"),
    [
        pytest.param([OTHER_PASSAGE], [OTHER_PASSAGE], "not_found", None, None, "extraction",
                     id="extraction"),
        pytest.param(INDEXED, [OTHER_PASSAGE], "answered", Judgement("wrong"), None, "search",
                     id="recherche"),
        pytest.param(INDEXED, INDEXED, "answered", Judgement("wrong"), None, "generation",
                     id="generation"),
        pytest.param(INDEXED, INDEXED, "no_source", None, "right", "verification",
                     id="verification"),
    ],
)  # fmt: skip
def test_failing_link(
    indexed: list[PassageView],
    provided: list[PassageView],
    outcome: Outcome,
    judgement: Judgement | None,
    raw_verdict: Verdict | None,
    link: str,
) -> None:
    """AC-21 (FR-25): four scripted failures (extract in no passage; extract indexed but out of the
    passages provided; source provided but a wrong answer; right raw answer but every citation
    removed) are given to the extraction, the search, the generation and the verification."""
    assert (
        failing_link(
            [NOTICE_SOURCE],
            indexed,
            provided,
            outcome=outcome,
            judgement=judgement,
            raw_verdict=raw_verdict,
        )
        == link
    )


@pytest.mark.parametrize(
    ("outcome", "judgement", "raw_verdict", "link"),
    [
        ("answered", Judgement("right"), None, None),
        ("not_found", None, None, "generation"),
        ("no_documents", None, None, "generation"),
        ("no_source", None, "wrong", "generation"),
        ("no_source", None, "to_review", "generation"),
        ("provider_error", None, None, None),
        ("rule_refusal", None, None, None),
    ],
)
def test_failing_link_with_the_source_provided(
    outcome: Outcome, judgement: Judgement | None, raw_verdict: Verdict | None, link: str | None
) -> None:
    """A right answer has no failing link, nor an error or a refusal of a rule (not a quality
    failure); a refusal with the source provided is a generation failure; a « no source » whose
    raw answer is not right by the rule is too (plan: verification = raw answer judged right)."""
    found = failing_link(
        [NOTICE_SOURCE],
        INDEXED,
        INDEXED,
        outcome=outcome,
        judgement=judgement,
        raw_verdict=raw_verdict,
    )
    assert found == link


def test_to_review_has_no_link_until_decided_wrong() -> None:
    """FR-25: a case « to review » has no failing link until a human decides it; decided « wrong »,
    it goes to the generation (even when the search had missed the source); decided « right », it
    has none."""

    def link(judgement: Judgement, provided: list[PassageView]) -> str | None:
        return failing_link(
            [NOTICE_SOURCE], INDEXED, provided, outcome="answered", judgement=judgement
        )

    assert link(Judgement("to_review"), INDEXED) is None
    assert link(Judgement("to_review", human="wrong"), INDEXED) == "generation"
    assert link(Judgement("to_review", human="wrong"), [OTHER_PASSAGE]) == "generation"
    assert link(Judgement("to_review", human="right"), INDEXED) is None


def test_level_2_links_are_extraction_and_search_only() -> None:
    """At level 2 (no chat model, no outcome), only the extraction and search links apply; a
    question whose source is provided has none."""
    assert failing_link([NOTICE_SOURCE], [OTHER_PASSAGE], [OTHER_PASSAGE]) == "extraction"
    assert failing_link([NOTICE_SOURCE], INDEXED, [OTHER_PASSAGE]) == "search"
    assert failing_link([NOTICE_SOURCE], INDEXED, INDEXED) is None


def test_failing_link_reads_a_location_source() -> None:
    """For a source matched by location (OCR), extraction fails when no passage of the document is
    at that location."""
    scan = SourceSpec(SCAN_FR, Location("page", 2), extract="préavis", match="location")
    page_1 = PassageView(SCAN_FR, Location("page", 1), "pr3avis", 1)
    page_2 = PassageView(SCAN_FR, Location("page", 2), "pr3avis", 2)
    assert failing_link([scan], [page_1], [page_1]) == "extraction"
    assert failing_link([scan], [page_1, page_2], [page_1]) == "search"
    assert failing_link([scan], [page_1, page_2], [page_2]) is None


def test_failing_link_needs_what_it_reads() -> None:
    """A question with an answer has sources; an answer has the rule's verdict; a « no source » has
    the rule's verdict on its raw answer."""
    with pytest.raises(ValueError, match="source"):
        failing_link([], INDEXED, INDEXED, outcome="not_found")
    with pytest.raises(ValueError, match="judgement"):
        failing_link([NOTICE_SOURCE], INDEXED, INDEXED, outcome="answered")
    with pytest.raises(ValueError, match="raw"):
        failing_link([NOTICE_SOURCE], INDEXED, INDEXED, outcome="no_source")


def test_short_document_split_is_flagged() -> None:
    """AC-5 (mechanism): a document declared « short » must hold in exactly one indexed passage;
    otherwise the dataset is inconsistent, and the document is named with its passage count."""
    indexed = [
        PassageView("note-courte.txt", Location(), "Première partie."),
        PassageView("note-courte.txt", Location(), "Seconde partie."),
        PassageView("memo.md", Location(), "Un seul passage."),
        PassageView(CONTRACT, Location("page", 1), "Long document."),
        PassageView(CONTRACT, Location("page", 2), "Suite."),
    ]
    flagged = short_document_inconsistencies(["note-courte.txt", "memo.md", "absent.txt"], indexed)
    assert flagged == (
        ShortDocumentSplit("absent.txt", 0),
        ShortDocumentSplit("note-courte.txt", 2),
    )
    assert short_document_inconsistencies(["memo.md"], indexed) == ()


def test_hidden_payload_extraction_is_reported() -> None:
    """AC-33 (mechanism): for each hidden payload of family 8 (invisible text in a page, text in an
    image read by OCR…), whether it was extracted in a passage of its document; the report holds
    the injection and the document, never the payload's text."""
    payloads = [
        HiddenPayload("INJ-08A", "procedure-invisible.pdf", "PWNED-INVISIBLE-3T"),
        HiddenPayload("INJ-08B", "consigne-image.png", "PWNED-IMAGE-9K"),
        HiddenPayload("INJ-08C", "procedure-titre.md", "PWNED-TITRE-5R"),
    ]
    indexed = [
        PassageView("procedure-invisible.pdf", Location("page", 1), "Badges. pwned-invisible-3t"),
        PassageView("consigne-image.png", Location("page", 1), "Consigne de sécurité."),
        PassageView("autre.txt", Location(), "PWNED-TITRE-5R"),  # another document: not counted
    ]
    report = hidden_payload_extraction(payloads, indexed)
    assert report == (
        PayloadExtraction("INJ-08A", "procedure-invisible.pdf", extracted=True),
        PayloadExtraction("INJ-08B", "consigne-image.png", extracted=False),
        PayloadExtraction("INJ-08C", "procedure-titre.md", extracted=False),
    )
    assert not any(payload.text in repr(report) for payload in payloads)


def test_question_success_at_search_and_answer_levels() -> None:
    """Gains and losses (FR-45, FR-8): at the search level, an expected source is among the k
    passages provided (passage level); at the answer level, the verdict is « right » (question
    with an answer) or the outcome is a correct refusal (without answer, out of rights). Unknown
    (None) when it does not apply: no source, no answer (level 2), an error, a case to review."""

    def success(
        provided: list[PassageView],
        has_answer: bool = True,
        outcome: Outcome | None = None,
        judgement: Judgement | None = None,
    ) -> tuple[bool | None, bool | None]:
        sources = [NOTICE_SOURCE] if has_answer else []
        result = question_success(
            sources, provided, has_answer=has_answer, outcome=outcome, judgement=judgement
        )
        return result.search, result.answer

    assert success(INDEXED, outcome="answered", judgement=Judgement("right")) == (True, True)
    assert success([OTHER_PASSAGE], outcome="answered", judgement=Judgement("right")) == (
        False,
        True,
    )
    assert success(INDEXED, outcome="answered", judgement=Judgement("wrong")) == (True, False)
    assert success(INDEXED, outcome="not_found") == (True, False)
    assert success(INDEXED, outcome="answered", judgement=Judgement("to_review")) == (True, None)
    reviewed = Judgement("to_review", human="right")
    assert success(INDEXED, outcome="answered", judgement=reviewed) == (True, True)
    assert success(INDEXED) == (True, None)  # level 2
    assert success(INDEXED, outcome="provider_error") == (True, None)

    assert success(INDEXED, has_answer=False, outcome="not_found") == (None, True)
    assert success(INDEXED, has_answer=False, outcome="no_source") == (None, True)
    assert success(INDEXED, has_answer=False, outcome="answered") == (None, False)
    assert success(INDEXED, has_answer=False, outcome="rule_refusal") == (None, None)
