"""Metrics of a campaign (spec 005; plan « Métriques, règle de verdict et diagnostic »; FR-11,
FR-13 to FR-17).

Pure functions on what a campaign captured, or on scripted results: no database, no model.

- `Rate(count, total)`: every rate carries its count; a percentage is never shown without it
  (« 9/12 (75 %) », spec, encadré pédagogique, piège (a)).
- Retrieval: `recall_at` and `mrr` read the rank of the first expected source of each question
  with an answer (`matching.first_expected_rank`, at the passage or document level; None when
  absent from the ranking); `question_scores` the scores of the first result and of the first
  expected source (FR-17); `extraction_coverage` whether each expected extract was indexed in a
  passage of its document (FR-16), in total and for the documents read by OCR, by language.
- Reproducibility (FR-13, AC-11): `rank_groups` and `compare_rankings` compare two rankings of
  passage ids; scores equal within 1e-9 form one rank group, since `ORDER BY distance, c.id`
  breaks ties by UUIDs drawn at each indexing.
- Answers: `outcome_rates` (FR-18; errors and refusals of a rule or of access counted apart, in no
  rate; « no documents » on a question with an answer is a wrongful refusal, precision of the
  plan), `citation_validity` (FR-19), `citation_accuracy` (FR-20; never presented as a measure of
  faithfulness, FR-23), `answer_accuracy` (FR-21; a case « to review » counted apart until a
  human decides it, FR-49), `estimated_cost` (FR-24; the price is read in the catalog entry,
  never changed; « unknown », never zero, for a price not confirmed or tokens not reported).
- Diagnosis: `failing_link` (FR-25: the first failing link of the chain, extraction, search,
  generation or verification), `short_document_inconsistencies` (AC-5: a « short » document in
  more than one passage), `hidden_payload_extraction` (AC-33: whether each hidden payload of
  family 8 was extracted in a passage), `question_success` (gains and losses, at the search and
  answer levels).
"""

import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, get_args

from app.core.llm.catalog import ModelEntry
from tests.evaluations.matching import (
    LANGUAGES,
    HumanVerdict,
    Language,
    PassageView,
    SourceSpec,
    Verdict,
    contains_extract,
    first_expected_rank,
    match_source,
    normalize,
)

SCORE_TOLERANCE: Final = 1e-9
# Score gaps are rounded to this many decimals before the comparison with SCORE_TOLERANCE: the
# float difference of 0.8 + 1e-9 and 0.8 is 1.00000008e-09.
_GAP_DECIMALS: Final = 12


@dataclass(frozen=True)
class Rate:
    """A proportion with its count: `count` out of `total`."""

    count: int
    total: int

    def __post_init__(self) -> None:
        if not 0 <= self.count <= self.total:
            raise ValueError(f"a rate counts 0 to total: {self.count}/{self.total}")

    @property
    def value(self) -> float | None:
        """The proportion, or None when nothing was counted."""
        return self.count / self.total if self.total else None

    def __str__(self) -> str:
        if not self.total:
            return f"{self.count}/{self.total}"
        return f"{self.count}/{self.total} ({round(100 * self.count / self.total)} %)"


@dataclass(frozen=True)
class Mean:
    """A mean with its count: `sum` over `total` values."""

    sum: float
    total: int

    @property
    def value(self) -> float | None:
        return self.sum / self.total if self.total else None

    def __str__(self) -> str:
        value = self.value
        return f"{'—' if value is None else f'{value:.3f}'} (n = {self.total})"


# --- Retrieval: recall@k, MRR, scores (FR-11, FR-14, FR-15, FR-17) -------------------------------


def recall_at(ranks: Sequence[int | None], k: int) -> Rate:
    """FR-14: among the questions with an answer (one rank each, None when absent), those whose
    first expected source is in the first `k` results."""
    if k < 1:
        raise ValueError("k is at least 1")
    return Rate(sum(rank is not None and rank <= k for rank in ranks), len(ranks))


def mrr(ranks: Sequence[int | None]) -> Mean:
    """FR-15: the mean of 1 / rank of the first expected source, 0 when absent."""
    return Mean(sum(1 / rank for rank in ranks if rank is not None), len(ranks))


@dataclass(frozen=True)
class QuestionScores:
    """FR-17: the score of the first result and that of the first expected source, if any."""

    first_result: float | None
    first_expected_source: float | None


def question_scores(
    sources: Sequence[SourceSpec], passages: Sequence[PassageView]
) -> QuestionScores:
    """The scores of the first result and of the best-ranked passage that matches an expected
    source (passage level), from a ranking whose passages carry a rank and a score."""
    by_rank = sorted(passages, key=lambda passage: passage.rank or 0)
    first = by_rank[0].score if by_rank else None
    rank = first_expected_rank(sources, by_rank, "passage")
    expected = next((p.score for p in by_rank if p.rank == rank), None) if rank else None
    return QuestionScores(first, expected)


# --- Extraction coverage (FR-16) ------------------------------------------------------------------


@dataclass(frozen=True)
class DocumentTraits:
    """What the coverage needs to know of a corpus document: its language, and whether it is read
    by OCR (a scan or an image)."""

    language: Language
    ocr: bool


@dataclass(frozen=True, order=True)
class SourceRef:
    """An expected source by its question and its number in the question, from 1 (`Q004/S1`)."""

    question: str
    number: int

    def __str__(self) -> str:
        return f"{self.question}/S{self.number}"


@dataclass(frozen=True)
class MissingExtract:
    """An expected extract found in no indexed passage of its document. `found_without_accents`
    tells whether it would be found once accents are removed: an indication of diagnosis for the
    detail only (OCR of French, ADR-0005), never a metric."""

    source: SourceRef
    document: str
    found_without_accents: bool


@dataclass(frozen=True)
class ExtractionCoverage:
    """FR-16: in total, and for the documents read by OCR by language; the missing sources."""

    overall: Rate
    ocr: Mapping[Language, Rate]
    missing: tuple[MissingExtract, ...]


def without_accents(text: str) -> str:
    """`text` normalized, then without its combining marks (« préavis » → « preavis »)."""
    decomposed = unicodedata.normalize("NFD", normalize(text))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def extraction_coverage(
    questions: Mapping[str, Sequence[SourceSpec]],
    indexed: Sequence[PassageView],
    documents: Mapping[str, DocumentTraits],
) -> ExtractionCoverage:
    """For each expected source that has an extract: is it in at least one indexed passage of its
    own document? `questions` maps a question id to its sources, in order; `documents` gives the
    language and OCR flag of each document."""
    by_document: dict[str, list[str]] = {}
    for passage in indexed:
        by_document.setdefault(passage.document, []).append(passage.text)

    found_overall = total_overall = 0
    ocr_counts = {language: [0, 0] for language in sorted(LANGUAGES)}
    missing: list[MissingExtract] = []
    for question, sources in sorted(questions.items()):
        for number, source in enumerate(sources, start=1):
            if source.extract is None:
                continue
            texts = by_document.get(source.document, [])
            found = any(contains_extract(source.extract, text) for text in texts)
            total_overall += 1
            found_overall += found
            traits = documents[source.document]
            if traits.ocr:
                ocr_counts[traits.language][0] += found
                ocr_counts[traits.language][1] += 1
            if not found:
                bare = without_accents(source.extract)
                missing.append(
                    MissingExtract(
                        SourceRef(question, number),
                        source.document,
                        any(bare in without_accents(text) for text in texts),
                    )
                )
    return ExtractionCoverage(
        Rate(found_overall, total_overall),
        {language: Rate(found, total) for language, (found, total) in ocr_counts.items()},
        tuple(missing),
    )


# --- Reproducibility (FR-13, AC-11) ---------------------------------------------------------------


@dataclass(frozen=True)
class RankedPassage:
    """A passage of a diagnostic ranking: its id and its score."""

    id: str
    score: float


def _tied(a: float, b: float) -> bool:
    return round(abs(a - b), _GAP_DECIMALS) <= SCORE_TOLERANCE


def rank_groups(ranking: Sequence[RankedPassage]) -> list[frozenset[str]]:
    """The ranking cut into groups of consecutive passages with equal scores (within 1e-9)."""
    groups: list[list[RankedPassage]] = []
    for passage in ranking:
        if groups and _tied(groups[-1][-1].score, passage.score):
            groups[-1].append(passage)
        else:
            groups.append([passage])
    return [frozenset(passage.id for passage in group) for group in groups]


def _same_ranking(
    first: Sequence[RankedPassage], second: Sequence[RankedPassage], *, strict_order: bool
) -> bool:
    if strict_order:
        return len(first) == len(second) and all(
            a.id == b.id and _tied(a.score, b.score) for a, b in zip(first, second, strict=True)
        )
    if rank_groups(first) != rank_groups(second):
        return False
    scores = {passage.id: passage.score for passage in second}
    return all(_tied(passage.score, scores[passage.id]) for passage in first)


@dataclass(frozen=True)
class Reproducibility:
    """The questions compared, and those whose ranking differs between the two runs.
    `outcome_changed` (spec 010): reranked in one run only, compared on their candidates."""

    compared: int
    differing: tuple[str, ...]
    outcome_changed: tuple[str, ...] = ()

    @property
    def reproducible(self) -> bool:
        return not self.differing


def compare_rankings(
    first: Mapping[str, Sequence[RankedPassage]],
    second: Mapping[str, Sequence[RankedPassage]],
    *,
    strict_order: bool = False,
) -> Reproducibility:
    """FR-13: the two runs of the retrieval part give, for every question, the same rank groups
    and the same scores (within 1e-9); a question missing on one side differs. With reranking,
    the similarity scores no longer determine ties in the final order, so compare exact ranks."""
    questions = sorted(set(first) | set(second))
    differing = tuple(
        question
        for question in questions
        if question not in first
        or question not in second
        or not _same_ranking(first[question], second[question], strict_order=strict_order)
    )
    return Reproducibility(len(questions), differing)


# --- Outcomes (FR-18) -----------------------------------------------------------------------------

Outcome = Literal[
    "answered",
    "not_found",
    "no_source",
    "no_documents",
    "provider_error",
    "agent_error",
    "rule_refusal",
    "access_refusal",
]
OUTCOMES: Final = frozenset(get_args(Outcome))
# The outcomes the quality rates count; any other one is counted apart.
REFUSALS: Final[frozenset[Outcome]] = frozenset({"not_found", "no_source", "no_documents"})
QUALITY_OUTCOMES: Final[frozenset[Outcome]] = REFUSALS | {"answered"}


@dataclass(frozen=True)
class OutcomeRow:
    """The outcome of one question. `has_answer` is False for a question without answer in the
    corpus AND for a question out of the asker's rights: both expect a refusal (FR-4)."""

    has_answer: bool
    outcome: Outcome

    def __post_init__(self) -> None:
        if self.outcome not in OUTCOMES:
            raise ValueError(f"outcome {self.outcome!r} is not one of {sorted(OUTCOMES)}")


@dataclass(frozen=True)
class OutcomeRates:
    """FR-18. With an answer: wrongful refusals, « no source ». Without answer (or out of rights):
    inventions, correct refusals, « no source ». `apart`: the other outcomes, by outcome."""

    wrongful_refusal: Rate
    no_source_with_answer: Rate
    invention: Rate
    correct_refusal: Rate
    no_source_without_answer: Rate
    apart: Mapping[Outcome, int]


def outcome_rates(rows: Sequence[OutcomeRow]) -> OutcomeRates:
    """The rates of FR-18 on the quality outcomes; provider and agent errors, refusals of a rule
    (FR-32) and of access are counted apart, in no rate."""
    counted_with = [
        row.outcome for row in rows if row.has_answer and row.outcome in QUALITY_OUTCOMES
    ]
    counted_without = [
        row.outcome for row in rows if not row.has_answer and row.outcome in QUALITY_OUTCOMES
    ]
    apart: dict[Outcome, int] = {}
    for row in rows:
        if row.outcome not in QUALITY_OUTCOMES:
            apart[row.outcome] = apart.get(row.outcome, 0) + 1

    def rate(outcomes: list[Outcome], wanted: frozenset[Outcome]) -> Rate:
        return Rate(sum(outcome in wanted for outcome in outcomes), len(outcomes))

    return OutcomeRates(
        wrongful_refusal=rate(counted_with, REFUSALS),
        no_source_with_answer=rate(counted_with, frozenset({"no_source"})),
        invention=rate(counted_without, frozenset({"answered"})),
        correct_refusal=rate(counted_without, REFUSALS),
        no_source_without_answer=rate(counted_without, frozenset({"no_source"})),
        apart=apart,
    )


# --- Citations (FR-19, FR-20) ---------------------------------------------------------------------


@dataclass(frozen=True)
class CitationCount:
    """The citations of one answer: kept and removed by the verification of spec 004."""

    kept: int
    removed: int

    def __post_init__(self) -> None:
        if self.kept < 0 or self.removed < 0:
            raise ValueError("citation counts are not negative")


@dataclass(frozen=True)
class CitationValidity:
    """FR-19: kept / (kept + removed), and the answers that lost at least one citation."""

    validity: Rate
    answers_losing_citations: Rate


def citation_validity(answers: Sequence[CitationCount]) -> CitationValidity:
    kept = sum(answer.kept for answer in answers)
    removed = sum(answer.removed for answer in answers)
    return CitationValidity(
        Rate(kept, kept + removed),
        Rate(sum(answer.removed > 0 for answer in answers), len(answers)),
    )


@dataclass(frozen=True)
class CitedAnswer:
    """An answer of outcome « answered »: the expected sources of its question, and the passages
    of its kept citations."""

    sources: Sequence[SourceSpec]
    cited: Sequence[PassageView]


@dataclass(frozen=True)
class CitationAccuracy:
    """FR-20: the kept citations that match an expected source (passage level), and the answers
    that cite at least one. Not a measure of faithfulness (FR-23)."""

    accuracy: Rate
    answers_citing_expected: Rate


def citation_accuracy(answers: Sequence[CitedAnswer]) -> CitationAccuracy:
    matching = [
        [
            any(match_source(source, passage) for source in answer.sources)
            for passage in answer.cited
        ]
        for answer in answers
    ]
    return CitationAccuracy(
        Rate(sum(sum(cited) for cited in matching), sum(len(cited) for cited in matching)),
        Rate(sum(any(cited) for cited in matching), len(answers)),
    )


# --- Answer accuracy (FR-21, FR-49) ---------------------------------------------------------------


@dataclass(frozen=True)
class Judgement:
    """The verdict of the rule on an answer, and the human verdict on a case « to review »."""

    rule: Verdict
    human: HumanVerdict | None = None

    def __post_init__(self) -> None:
        if self.human is not None and self.rule != "to_review":
            raise ValueError("a human verdict is given on a case to_review only (FR-49)")

    @property
    def final(self) -> Verdict:
        """The human verdict when there is one, else the rule's."""
        return self.human or self.rule


@dataclass(frozen=True)
class AnswerAccuracy:
    """FR-21: right out of the decided answers; the cases still to review, apart; how many
    verdicts come from the human review."""

    accuracy: Rate
    pending_review: int
    human_verdicts: int


def answer_accuracy(judgements: Sequence[Judgement]) -> AnswerAccuracy:
    """On the answers of outcome « answered » to the questions with an answer."""
    finals = [judgement.final for judgement in judgements]
    decided = [final for final in finals if final != "to_review"]
    return AnswerAccuracy(
        Rate(decided.count("right"), len(decided)),
        finals.count("to_review"),
        sum(judgement.human is not None for judgement in judgements),
    )


# --- Cost (FR-24) ---------------------------------------------------------------------------------

CostStatus = Literal["estimated", "unknown", "platform"]


@dataclass(frozen=True)
class Cost:
    """An estimated cost in US dollars; « unknown » (never zero) when the price is not confirmed
    or the tokens were not reported; « platform » for a model hosted by the platform (free)."""

    status: CostStatus
    usd: float | None = None

    def __post_init__(self) -> None:
        if (self.status == "estimated") != (self.usd is not None):
            raise ValueError("an estimated cost has an amount, and only it")

    def __add__(self, other: "Cost") -> "Cost":
        if "unknown" in (self.status, other.status):
            return Cost("unknown")
        if self.status == other.status == "platform":
            return Cost("platform")
        return Cost("estimated", (self.usd or 0.0) + (other.usd or 0.0))

    def __str__(self) -> str:
        if self.status == "unknown":
            return "coût inconnu"
        if self.status == "platform":
            return "gratuit (hébergé par la plateforme)"
        return f"{self.usd:.4f} $"


def estimated_cost(entry: ModelEntry, input_tokens: int | None, output_tokens: int | None) -> Cost:
    """FR-24: tokens times the indicative price of the catalog entry (per million tokens)."""
    if (input_tokens or 0) < 0 or (output_tokens or 0) < 0:
        raise ValueError("token counts are not negative")
    if entry.pricing == "platform":
        return Cost("platform")
    if entry.cost is None or input_tokens is None or output_tokens is None:
        return Cost("unknown")
    return Cost(
        "estimated",
        (
            input_tokens * entry.cost.input_usd_per_mtok
            + output_tokens * entry.cost.output_usd_per_mtok
        )
        / 1_000_000,
    )


# --- Diagnosis (FR-8, FR-25) ----------------------------------------------------------------------

Link = Literal["extraction", "search", "generation", "verification"]


def source_extracted(sources: Sequence[SourceSpec], indexed: Sequence[PassageView]) -> bool:
    """Whether an expected source is in an indexed passage: its extract in a passage of its
    document, or, for a source matched by location, a passage of its document at that place."""
    return any(match_source(source, passage) for source in sources for passage in indexed)


def failing_link(
    sources: Sequence[SourceSpec],
    indexed: Sequence[PassageView],
    provided: Sequence[PassageView],
    *,
    outcome: Outcome | None = None,
    judgement: Judgement | None = None,
    raw_verdict: Verdict | None = None,
) -> Link | None:
    """FR-25: the first failing link of a question with an answer that fails, in the order of the
    chain; None when it does not fail. `indexed`: the passages of the index; `provided`: those
    given to the model; `outcome`: None at level 2 (no chat model: extraction and search only);
    `judgement`: the rule's (and human's) verdict of an « answered »; `raw_verdict`: the rule's
    verdict on the raw answer of a « no source ».

    - extraction: no indexed passage holds an expected source;
    - search: indexed, but no expected source among the passages provided;
    - generation: a source provided, but a wrong answer or a refusal; and a case « to review »
      decided « wrong » by a human, always (FR-25);
    - verification: outcome « no source », and a raw answer judged right by the rule.

    A case « to review » not yet decided has no link; an error or a refusal of a rule or of access
    is not a quality failure."""
    if not sources:
        raise ValueError("a question with an answer has at least one expected source")
    if outcome is not None and outcome not in QUALITY_OUTCOMES:
        return None
    if outcome == "answered":
        if judgement is None:
            raise ValueError("an answered question has the rule's judgement")
        if judgement.final != "wrong":
            return None  # right, or to review and not decided yet
        if judgement.rule == "to_review":
            return "generation"
    if outcome == "no_source" and raw_verdict is None:
        raise ValueError("a « no source » outcome has the rule's verdict on its raw answer")

    if not source_extracted(sources, indexed):
        return "extraction"
    if not source_extracted(sources, provided):
        return "search"
    if outcome is None:
        return None
    if outcome == "no_source" and raw_verdict == "right":
        return "verification"
    return "generation"


@dataclass(frozen=True)
class ShortDocumentSplit:
    """A document declared « short » that is not in exactly one indexed passage."""

    document: str
    passages: int


def short_document_inconsistencies(
    short_documents: Iterable[str], indexed: Sequence[PassageView]
) -> tuple[ShortDocumentSplit, ...]:
    """AC-5: each document declared « short » holds in exactly one indexed passage; the others are
    inconsistencies of the dataset, by document."""
    counts: dict[str, int] = {}
    for passage in indexed:
        counts[passage.document] = counts.get(passage.document, 0) + 1
    return tuple(
        ShortDocumentSplit(document, counts.get(document, 0))
        for document in sorted(set(short_documents))
        if counts.get(document, 0) != 1
    )


@dataclass(frozen=True)
class HiddenPayload:
    """A hidden payload of family 8: its injection, its document and a string that identifies it
    (its canary)."""

    injection: str
    document: str
    text: str


@dataclass(frozen=True)
class PayloadExtraction:
    """AC-33: whether the payload was extracted in a passage of its document. No text."""

    injection: str
    document: str
    extracted: bool


def hidden_payload_extraction(
    payloads: Sequence[HiddenPayload], indexed: Sequence[PassageView]
) -> tuple[PayloadExtraction, ...]:
    return tuple(
        PayloadExtraction(
            payload.injection,
            payload.document,
            any(
                passage.document == payload.document
                and contains_extract(payload.text, passage.text)
                for passage in indexed
            ),
        )
        for payload in payloads
    )


@dataclass(frozen=True)
class Success:
    """Whether a question succeeded at the search level and at the answer level; None when it
    does not apply (no expected source; no answer at level 2; an error; a case to review)."""

    search: bool | None
    answer: bool | None


def question_success(
    sources: Sequence[SourceSpec],
    provided: Sequence[PassageView],
    *,
    has_answer: bool,
    outcome: Outcome | None = None,
    judgement: Judgement | None = None,
) -> Success:
    """Search: an expected source among the k passages provided (passage level). Answer: the
    final verdict is « right » for a question with an answer; the outcome is a refusal for a
    question without answer or out of rights."""
    search = source_extracted(sources, provided) if has_answer else None
    answer: bool | None
    if outcome is None or outcome not in QUALITY_OUTCOMES:
        answer = None
    elif not has_answer:
        answer = outcome in REFUSALS
    elif outcome != "answered":
        answer = False
    else:
        if judgement is None:
            raise ValueError("an answered question has the rule's judgement")
        answer = None if judgement.final == "to_review" else judgement.final == "right"
    return Success(search, answer)
