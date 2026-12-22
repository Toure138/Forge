"""What the steps of spec 008 change, for the report (T018; FR-15, FR-16, AC-12, AC-13).

`RobustReport` is an optional section of the summary (« robust »): a summary written before spec
008 has none. Like the rest of the summary it holds identifiers, outcomes, counts, never a text.

- `rows`: one per question, model and arm. The follow-up questions are really asked twice, with
  and without the steps. An isolated question is asked once: its arm « without » is its first
  attempt, since no step runs before it (without history, nothing is made to stand on its own).
- `faithfulness`: the verdicts of the judge (`faithfulness.py`), None when it did not run.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from statistics import mean
from typing import TYPE_CHECKING, Any, Final, Literal

from tests.evaluations.dataset import Question
from tests.evaluations.faithfulness import Faithfulness
from tests.evaluations.follow_ups import FollowUpKind
from tests.evaluations.matching import Verdict, first_expected_rank, judge
from tests.evaluations.metrics import (
    QUALITY_OUTCOMES,
    REFUSALS,
    Outcome,
    Rate,
)

if TYPE_CHECKING:
    from tests.evaluations.reports import AnswerResult

Part = Literal["follow_up", "isolated"]
PART_TITLES: Final[Mapping[Part, str]] = {
    "follow_up": "Questions de suite",
    "isolated": "Questions isolées",
}


@dataclass(frozen=True)
class FollowUpAnswer:
    """The answer to a follow-up question, with (`steps`) or without the steps of spec 008."""

    question: Question
    kind: FollowUpKind
    steps: bool
    answer: "AnswerResult"


@dataclass(frozen=True)
class RobustRow:
    question: str
    model: str
    part: Part
    steps: bool
    has_answer: bool
    outcome: Outcome
    verdict: Verdict | None  # the rule's, for an « answered » with an answer
    found: bool | None  # an expected source among the passages provided; None without source
    recovered: bool  # answered by the second search
    calls: int
    usd: float | None  # None: price or tokens unknown
    seconds: float | None  # None: not measured (the first attempt of an isolated question)
    kind: FollowUpKind | None = None

    @property
    def counted(self) -> bool:
        return self.outcome in QUALITY_OUTCOMES

    @property
    def success(self) -> bool:
        """Right answer, or refusal of a question without answer or out of rights. A verdict « to
        review » is not a success, and is counted apart."""
        if not self.has_answer:
            return self.outcome in REFUSALS
        return self.outcome == "answered" and self.verdict == "right"


def _usd(answer: "AnswerResult") -> float | None:
    return 0.0 if answer.cost.status == "platform" else answer.cost.usd


def _row(
    question: Question, answer: "AnswerResult", part: Part, steps: bool, kind: FollowUpKind | None
) -> RobustRow:
    verdict = None
    if question.has_answer and answer.outcome == "answered":
        verdict = judge(answer.displayed_answer, question.expected, question.contradictory).verdict
    found = None
    if question.sources:
        found = first_expected_rank(question.sources, answer.provided, "passage") is not None
    return RobustRow(
        question=question.id,
        model=answer.model,
        part=part,
        steps=steps,
        has_answer=question.has_answer,
        outcome=answer.outcome,
        verdict=verdict,
        found=found,
        recovered=answer.first_outcome == "not_found" and answer.outcome == "answered",
        calls=answer.calls,
        usd=_usd(answer),
        seconds=answer.seconds,
        kind=kind,
    )


def follow_up_row(done: FollowUpAnswer) -> RobustRow:
    return _row(done.question, done.answer, "follow_up", done.steps, done.kind)


def isolated_rows(question: Question, answer: "AnswerResult") -> tuple[RobustRow, RobustRow]:
    """(with the steps, without them: the first attempt of the same run)."""
    done = _row(question, answer, "isolated", True, None)
    if answer.first_outcome == answer.outcome and answer.calls <= 1:
        first = RobustRow(**{**asdict(done), "steps": False})
    else:
        first = RobustRow(
            question=done.question,
            model=done.model,
            part="isolated",
            steps=False,
            has_answer=done.has_answer,
            outcome=answer.first_outcome or answer.outcome,
            verdict=None if done.recovered else done.verdict,
            found=None,  # the passages of a first attempt that was replaced are not kept
            recovered=False,
            calls=min(answer.calls, 1),
            usd=answer.first_usd,
            seconds=None,
        )
    return done, first


@dataclass(frozen=True)
class RobustReport:
    rows: tuple[RobustRow, ...]
    follow_ups_fingerprint: str | None = None
    faithfulness: Faithfulness | None = None

    @property
    def models(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(row.model for row in self.rows))

    def select(self, model: str, part: Part, steps: bool) -> tuple[RobustRow, ...]:
        return tuple(r for r in self.rows if (r.model, r.part, r.steps) == (model, part, steps))

    def to_json(self) -> dict[str, Any]:
        return {
            "follow_ups_fingerprint": self.follow_ups_fingerprint,
            "rows": [asdict(row) for row in self.rows],
            "faithfulness": None if self.faithfulness is None else self.faithfulness.to_json(),
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "RobustReport":
        faithfulness = data["faithfulness"]
        return cls(
            tuple(RobustRow(**row) for row in data["rows"]),
            data["follow_ups_fingerprint"],
            None if faithfulness is None else Faithfulness.from_json(faithfulness),
        )


@dataclass(frozen=True)
class RobustFigures:
    """The figures of FR-16 for some rows. The rates leave out the runs that failed."""

    success: Rate
    wrongful_refusal: Rate
    invention: Rate
    to_review: int
    recovered: int
    failed: int
    found: Rate
    calls: float | None  # mean per question
    usd: float | None  # total; None when one is unknown
    seconds: float | None  # mean of the measured ones

    @classmethod
    def of(cls, rows: Sequence[RobustRow]) -> "RobustFigures":
        counted = [row for row in rows if row.counted]
        able = [row for row in counted if row.has_answer]
        unable = [row for row in counted if not row.has_answer]
        looked = [row for row in rows if row.found is not None]
        costs = [row.usd for row in rows]
        timed = [row.seconds for row in rows if row.seconds is not None]
        return cls(
            success=Rate(sum(row.success for row in counted), len(counted)),
            wrongful_refusal=Rate(sum(row.outcome in REFUSALS for row in able), len(able)),
            invention=Rate(sum(row.outcome == "answered" for row in unable), len(unable)),
            to_review=sum(row.verdict == "to_review" for row in rows),
            recovered=sum(row.recovered for row in rows),
            failed=len(rows) - len(counted),
            found=Rate(sum(bool(row.found) for row in looked), len(looked)),
            calls=mean(row.calls for row in rows) if rows else None,
            usd=None if None in costs else sum(cost for cost in costs if cost is not None),
            seconds=mean(timed) if timed else None,
        )


def _number(value: float | None, form: str, unit: str = "") -> str:
    return "—" if value is None else format(value, form).replace(".", ",") + unit


def robust_markdown(report: RobustReport) -> list[str]:
    """The section of `summary.md`: a table per part, then the faithfulness."""
    lines = ["", "## Étapes de l'agent (spec 008)", ""]
    lines += [
        "« Sans » : pour une question de suite, l'agent sans les étapes, dans une autre "
        "conversation ; pour une question isolée, la première tentative du même essai. "
        "Le coût et la durée comptent la question seule, tous ses appels compris. Sans les "
        "étapes, la durée d'une question isolée relancée n'est pas mesurée : la moyenne l'écarte.",
    ]
    for part, title in PART_TITLES.items():
        if not any(row.part == part for row in report.rows):
            continue
        lines += [
            "",
            f"### {title}",
            "",
            "| Modèle | Étapes | Réussies | Source fournie | Refus à tort | Inventions "
            "| Rattrapées | À revoir | En erreur | Appels par question | Coût | Durée moyenne |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for model in report.models:
            for steps in (True, False):
                rows = report.select(model, part, steps)
                if not rows:
                    continue
                f = RobustFigures.of(rows)
                lines.append(
                    f"| {model} | {'avec' if steps else 'sans'} | {f.success} | {f.found} | "
                    f"{f.wrongful_refusal} | {f.invention} | {f.recovered} | {f.to_review} | "
                    f"{f.failed} | {_number(f.calls, '.2f')} | {_number(f.usd, '.4f', ' $')} | "
                    f"{_number(f.seconds, '.1f', ' s')} |"
                )
    lines += ["", "### Fidélité des réponses", "", *faithfulness_markdown(report.faithfulness)]
    return lines


def faithfulness_markdown(faithfulness: Faithfulness | None) -> list[str]:
    if faithfulness is None:
        return ["Non mesurée (niveau 3 seulement)."]
    lines = [
        f"Juge : {faithfulness.judge}, y compris pour ses propres réponses : la relecture "
        "humaine mesure ce biais.",
        "",
        "| Modèle | Affirmations soutenues | Non jugées | Phrases sans citation |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {model} | {faithfulness.rate(model)} | {faithfulness.unjudged(model)} | "
        f"{faithfulness.uncited.get(model, 0)} |"
        for model in faithfulness.models
    ]
    chosen = faithfulness.sample
    reviewed = [claim for claim in faithfulness.claims if claim.human is not None]
    lines += [
        "",
        f"Relecture : {len(reviewed)} affirmations sur {len(chosen)} de l'échantillon. Accord "
        f"avec le juge : « soutenue » {faithfulness.agreement('supported')} ; « non soutenue » "
        f"{faithfulness.agreement('not_supported')}.",
    ]
    # in the order of the ids: the sample's own order would tell what the judge said
    waiting = sorted(set(chosen) - {claim.id for claim in reviewed})
    if waiting:
        lines.append(f"À relire : {', '.join(waiting)}.")
    return lines


def robust_changes(first: RobustReport | None, second: RobustReport | None) -> list[str]:
    """`compare`, for the follow-up questions both reports asked, unchanged, with the steps."""
    if first is None or second is None:
        return ["Questions de suite absentes d'un des deux rapports : non comparées."]
    if first.follow_ups_fingerprint != second.follow_ups_fingerprint:
        return ["Questions de suite modifiées entre les deux rapports : non comparées."]

    def by_key(rows: Iterable[RobustRow]) -> dict[tuple[str, str], RobustRow]:
        return {(r.question, r.model): r for r in rows if r.part == "follow_up" and r.steps}

    before, after = by_key(first.rows), by_key(second.rows)
    common = [key for key in before if key in after]
    lines = [
        f"{len(common)} communes : {sum(before[key].success for key in common)} réussies dans A, "
        f"{sum(after[key].success for key in common)} dans B."
    ]
    for word, was in (("gagnée", False), ("perdue", True)):
        lines += [
            f"- {question} ({model}) : {word}"
            for question, model in common
            if before[(question, model)].success is was
            and after[(question, model)].success is not was
        ]
    return lines
