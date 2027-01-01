"""Run context of the RAG agent (spec 004; plan P11, « Contexte d'exécution », amended after
T001; review m1 of spec 003; spec 008).

The route builds one `RagContext` per run and passes it with `ainvoke(..., context=...)` /
`astream(..., context=...)`. It is never part of the state: the state is data only.

- `search(query)` is bound by the route to the organization, the user, the readable bases of the
  conversation and `top_k`; the graph chooses the TEXT only (spec 008, FR-8). `None` searches the
  question as written, with its vector computed by the route BEFORE the run; another text is
  embedded in the call. Each call is a short transaction that reads the membership again in the
  SQL (P10), and checks Drive again;
- `still_citable(chunk_ids)` gives, of `chunk_ids`, those still citable now (AC-42), for the
  passages of the LAST search;
- `top_k` bounds the passages given to the model, whatever `search` returns;
- `robust` turns on the steps of spec 008 (`RAG_ROBUST_STEPS`);
- `instructions` are those of the configured agent of the run (spec 009), "" for the built-in one.
  Untrusted: only the node `generate` reads them, for the prompt. The compiled graph is shared
  between agents, so they come with the run, never with the graph nor its state;
- `as_table`: the user asked for a table with this question (spec 027). Read by `generate` only too;
- `page` is the page shared by the browser copilot (spec 042), untrusted, for this run only. Read by
  `generate` and `verify`, never by what writes a search;
- `questions_only`: the past answers may hold the text of such a page, so that `contextualize` reads
  the past questions alone (spec 042, FR-14);
- `calculator`: on the sheets attached to the conversation, when there are any (spec 048); it asks
  the model through the graph, and Forge calculates. It belongs to the run like `search`;
- `record_call` is told of each finished call to the model, for the usage log (numbers only).

`RetrievalError` wraps any failure of the search or of the check. It is neither a
`ConnectionError` nor a `TimeoutError`: a database that does not answer, or an internal deadline,
is an agent error, never taken for an unavailable model (`classify_provider_error`).
`QueryEmbeddingError`: the text of a search written by the model could not be embedded; the graph
falls back on what it has.
"""

from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from app.agents.rag.citations import VerifiedAnswer
from app.agents.rag.page import SharedPage
from app.services.search import Passage


class RetrievalError(Exception):
    """The search or the citation check of a RAG run failed (never a provider failure)."""


class RunClosed(Exception):
    """A question of the browser copilot (spec 042) that may no longer go on: what was allowed when
    it came is not any more. `code` and `message` are told to the person."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code, self.message = code, message


class QueryEmbeddingError(Exception):
    """The vector of a rewritten question is unavailable."""


@dataclass(frozen=True)
class ModelCall:
    """The tokens of one finished call; None when the provider gives none. `preparing`: made by the
    model that only prepares the search (`RagContext.preparing`)."""

    input_tokens: int | None
    output_tokens: int | None
    preparing: bool = False


def _ignore(call: ModelCall) -> None:
    return None


async def _alive() -> None:
    return None


# One call to the model of the answer, that may answer with the form given.
AskForm = Callable[[list[BaseMessage], type[BaseModel]], Awaitable[AIMessage]]


class MadeCalculation(Protocol):
    """What Forge calculated for a question, or that it could not (spec 048). `zone`: what the
    model is told of it, escaped, "" when there is no result; `rule`: what it must do with it;
    `asked`: the question did ask for a calculation, as far as Forge knows."""

    @property
    def zone(self) -> str: ...
    @property
    def rule(self) -> str: ...
    @property
    def sources(self) -> Sequence[Passage]: ...
    @property
    def asked(self) -> bool: ...
    def sourced(self, draft: str) -> str:
        """The draft with, beside each mark of the calculation, what holds its rights."""
        ...

    def settled(self, answer: VerifiedAnswer) -> VerifiedAnswer:
        """The checked answer, each mark of the calculation become a number."""
        ...


class Calculator(Protocol):
    async def make(
        self, question: str, passages: Sequence[Passage], ask: AskForm, begin: Callable[[], None]
    ) -> MadeCalculation | None:
        """None: the question asks for no calculation, or nothing found can be calculated on.
        `passages`: those of the search; `begin`: to call once there is something to do."""
        ...


@dataclass(frozen=True)
class RagContext:
    search: Callable[[str | None], Awaitable[Sequence[Passage]]]
    still_citable: Callable[[Sequence[UUID]], Awaitable[Collection[UUID]]]
    top_k: int
    robust: bool = True
    record_call: Callable[[ModelCall], None] = _ignore
    check_alive: Callable[[], Awaitable[None]] = _alive
    instructions: str = ""
    as_table: bool = False
    page: SharedPage | None = None
    questions_only: bool = False
    # Spec 038 (FR-7): the model that words the searches; None: the one that answers.
    preparing: BaseChatModel | None = None
    calculator: Calculator | None = None
    # Spec 061 (FR-6): what Forge writes of the assistant when it is asked about; None: no one to
    # introduce, the question is searched like any other.
    about: Callable[[], Awaitable[str]] | None = None
