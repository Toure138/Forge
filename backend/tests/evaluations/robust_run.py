"""The follow-up questions and the judge in a campaign (spec 008, T015, T016; FR-14 to FR-16).

`ask_follow_ups` plays each conversation twice through the real route, in two conversations: with
the steps of the agent and without them (`agent_steps` switches `RAG_ROBUST_STEPS` of the
applications, nothing else). The previous questions are really asked: the history is the agent's.
Every question goes through `CampaignChain.trace` (diagnostic, fidelity, cap, leak marks).

`judge_answers` cuts the answers into cited claims and asks the judge about each one, at most
`JUDGE_MAX_CLAIMS` of them, under the campaign's cap.
"""

import hashlib
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from langchain_core.language_models import BaseChatModel

from app.core.llm.catalog import Catalog, ModelEntry
from tests.evaluations.execution import JUDGE_MAX_CLAIMS, CostCap
from tests.evaluations.faithfulness import (
    ClaimResult,
    ClaimText,
    Faithfulness,
    claims_of,
    judge_messages,
    read_verdict,
)
from tests.evaluations.follow_ups import FollowUp
from tests.evaluations.metrics import estimated_cost
from tests.evaluations.robust_report import FollowUpAnswer

if TYPE_CHECKING:
    from tests.evaluations.campaign import CampaignChain, LeakWatch, QuestionTrace
    from tests.evaluations.reports import AnswerResult

FollowUpKey = tuple[str, str, bool]  # (question id, model id, with the steps)


@contextmanager
def agent_steps(chain: "CampaignChain", on: bool) -> Iterator[None]:
    """`RAG_ROBUST_STEPS` set to `on` in every application of `chain`, then put back."""
    apps: dict[int, Any] = {id(p.client.app): p.client.app for p in chain.personas.values()}
    before = {key: app.state.settings for key, app in apps.items()}
    try:
        for app in apps.values():
            app.state.settings = app.state.settings.model_copy(update={"rag_robust_steps": on})
        yield
    finally:
        for key, app in apps.items():
            app.state.settings = before[key]


def follow_up_label(question: str, steps: bool, model: str) -> str:
    return f"{question}/{'avec' if steps else 'sans'}/{model}"


def ask_follow_ups(
    chain: "CampaignChain",
    follow_ups: Iterable[FollowUp],
    watch: "LeakWatch",
    *,
    model_id: str,
    into: "dict[FollowUpKey, QuestionTrace]",
) -> None:
    """Each follow-up asked with the steps, then without; the traces go into `into` as they
    come."""
    for follow_up in follow_ups:
        question = follow_up.question
        for steps in (True, False):
            label = follow_up_label(question.id, steps, model_id)
            watch.mark(question.persona, label)
            with agent_steps(chain, steps):
                thread = None
                for number, text in enumerate((*follow_up.previous, question.text), start=1):
                    last = number > len(follow_up.previous)
                    trace = chain.trace(
                        label if last else f"{label}/{number}",
                        question.persona,
                        text,
                        question.bases,
                        model_id=model_id,
                        thread_id=thread,
                    )
                    thread = trace.asked.thread_id or thread
            into[(question.id, model_id, steps)] = trace


def follow_up_answers(
    follow_ups: Sequence[FollowUp],
    traces: "Mapping[FollowUpKey, QuestionTrace]",
    catalog: Catalog,
) -> tuple[FollowUpAnswer, ...]:
    known = {follow_up.id: follow_up for follow_up in follow_ups}
    return tuple(
        FollowUpAnswer(
            known[question].question, known[question].kind, steps, trace.answer_result(catalog)
        )
        for (question, _, steps), trace in traces.items()
    )


@dataclass
class Judging:
    """What the judge said so far (an interrupted campaign reports it)."""

    judge: str
    claims: list[ClaimResult] = field(default_factory=list)
    texts: list[ClaimText] = field(default_factory=list)
    uncited: dict[str, int] = field(default_factory=dict)

    @property
    def faithfulness(self) -> Faithfulness:
        return Faithfulness(self.judge, tuple(self.claims), dict(self.uncited))


def judge_answers(
    answers: "Iterable[AnswerResult]",
    model: BaseChatModel,
    entry: ModelEntry,
    cap: CostCap,
    into: Judging,
    *,
    limit: int = JUDGE_MAX_CLAIMS,
) -> None:
    """FR-15: the claims of every displayed answer, each judged against the passages it cites. Over
    `limit`, an order drawn from the ids chooses the claims; the others are « not judged », as when
    the judge fails or answers anything but a verdict."""
    ranks: dict[str, int] = {}
    waiting: list[tuple[ClaimResult, ClaimText]] = []
    for answer in answers:
        if answer.outcome != "answered":
            continue
        claims, uncited = claims_of(answer.displayed_answer)
        into.uncited[answer.model] = into.uncited.get(answer.model, 0) + uncited
        rank = ranks.setdefault(answer.model, len(ranks) + 1)
        for number, claim in enumerate(claims, start=1):
            name = f"{answer.question}-{rank}-{number}"
            cited = tuple(
                answer.kept[n - 1].text for n in claim.citations if 1 <= n <= len(answer.kept)
            )
            waiting.append(
                (
                    ClaimResult(name, answer.question, answer.model, None),
                    ClaimText(name, claim.text, cited),
                )
            )
    drawn = sorted(waiting, key=lambda pair: hashlib.sha256(pair[0].id.encode()).hexdigest())
    chosen = {result.id for result, _ in drawn[:limit]}
    for result, text in waiting:
        into.texts.append(text)
        verdict = None
        if result.id in chosen and text.extracts:
            messages = judge_messages(text.claim, text.extracts)
            estimate = cap.estimate(entry, messages)
            cap.before_call(estimate)
            tokens: tuple[int | None, int | None] = (None, None)
            try:
                reply = model.invoke(messages)
            except Exception:  # a failed call is « not judged », never a verdict
                pass
            else:
                verdict = read_verdict(str(reply.text))
                usage = getattr(reply, "usage_metadata", None)
                if usage is not None:
                    tokens = (usage["input_tokens"], usage["output_tokens"])
            cap.after_call(estimated_cost(entry, *tokens), estimate=estimate)
            cap.observe(entry.id, tokens[1])
        into.claims.append(ClaimResult(result.id, result.question, result.model, verdict))
