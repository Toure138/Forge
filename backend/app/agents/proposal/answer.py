"""What the model answers to a need, and its check (spec 021, plan P2 and P3; FR-10, FR-11, FR-13,
FR-14, FR-16).

`AnswerNeed` is a tool that is only described to the model: flat, with optional settings, because a
provider cannot describe the closed classes of a workflow. It decides nothing: `final` is what
Forge made of it with the rules of any workflow (`schemas/workflow_proposals.py`). One thing wrong
anywhere, and the whole answer is refused: no part of it is kept, and nothing tells which.

The texts below, descriptions included, are read by the model.
"""

from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, TypeAdapter, model_validator

from app.schemas.workflow_proposals import ProposalFinal

# « Faire valider », that Forge adds before « Lire » (FR-16): in French whatever the need is in.
ADDED_APPROVAL: Final = {"block": "approve", "name": "Vérifier la liste"}

_FINAL: Final[TypeAdapter[ProposalFinal]] = TypeAdapter(ProposalFinal)


class _Flat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    def filled(self) -> dict[str, Any]:
        """The fields the model gave a value to: it often leaves the others empty, not absent."""
        fields = {name: getattr(self, name) for name in type(self).model_fields}
        return {name: value for name, value in fields.items() if value not in (None, "", [])}


class ProposedQuestion(_Flat):
    """One question put to the person before each launch."""

    text: str = Field(description="The question, 200 characters at most.")
    kind: Literal["short", "long"] = Field(
        description="short: an answer of a few words. long: a longer text."
    )
    required: bool = Field(default=True, description="Whether an answer is required.")


class ProposedStep(_Flat):
    """One step. Fill only the settings of its block."""

    block: Literal["ask", "search", "approve", "read", "write"]
    name: str = Field(description="What the step does, in a few words, 80 characters at most.")
    why: str = Field(description="Why this step is there: one sentence, 300 characters at most.")
    questions: list[ProposedQuestion] | None = Field(
        default=None, description="ask only: 1 to 5 questions."
    )
    mode: Literal["topic", "recent"] | None = Field(
        default=None,
        description="search only, required: topic finds documents about a text; recent, those "
        "added lately.",
    )
    text: str | None = Field(
        default=None,
        description="search by topic only, required then: the words to search for, 300 characters "
        "at most.",
    )
    question_indexes: list[int] | None = Field(
        default=None,
        description="search by topic only: the positions, from 0, of the questions with a short "
        "answer to search for as well.",
    )
    recent_days: int | None = Field(
        default=None, description="recent search only: 7, 30 or 90, and no other number."
    )
    max_documents: int | None = Field(
        default=None, description="search only, required: 1 to 20 documents."
    )
    message: str | None = Field(
        default=None,
        description="approve only: what the person should check, 300 characters at most.",
    )
    instructions: str | None = Field(
        default=None,
        description="read and write only, required: what to note in each document, or what to "
        "write, 4000 characters at most.",
    )


class AnswerNeed(_Flat):
    """Answer the need with one of the three outcomes. Leave out the fields of the other two."""

    outcome: Literal["proposal", "precisions", "impossible"]
    name: str | None = Field(
        default=None,
        description="proposal only, required: the name of the workflow, 80 characters at most.",
    )
    description: str | None = Field(
        default=None,
        description="proposal only: what the workflow gives, 300 characters at most.",
    )
    steps: list[ProposedStep] | None = Field(
        default=None, description="proposal only, required: 2 to 6 steps, in order."
    )
    suited_base: str | None = Field(
        default=None,
        description="proposal only, required: the kind of documents that suits, in one sentence, "
        "never the name of a knowledge base.",
    )
    to_check: list[str] | None = Field(
        default=None,
        description="proposal only: 0 to 5 things you assumed, one sentence each, 300 characters "
        "at most.",
    )
    not_done: list[str] | None = Field(
        default=None,
        description="proposal only: 0 to 5 things the workflow will not do, one sentence each, "
        "300 characters at most.",
    )
    precisions: list[str] | None = Field(
        default=None,
        description="precisions only, required: 1 to 3 things to add to the need, one sentence "
        "each, 300 characters at most.",
    )
    reason: str | None = Field(
        default=None,
        description="impossible only, required: why, in one sentence, 300 characters at most.",
    )

    _final: ProposalFinal = PrivateAttr()

    @property
    def final(self) -> ProposalFinal:
        """The outcome, checked."""
        return self._final

    @model_validator(mode="after")
    def _follows_the_rules(self) -> "AnswerNeed":
        # Here, so that an answer that breaks a rule is as unusable as an unreadable one: asked
        # once more, then given up (`ask_model.propose`).
        content = self.filled()
        if self.steps:
            content |= _steps(self.steps)
        self._final = _FINAL.validate_python(content)
        return self


def _steps(proposed: list[ProposedStep]) -> dict[str, Any]:
    """The steps as a workflow has them, with « Faire valider » before each « Lire » that has none:
    it is added first, the rules then judge the whole."""
    steps: list[dict[str, Any]] = []
    why: list[str | None] = []
    for step in proposed:
        if step.block == "read" and (not steps or steps[-1]["block"] != "approve"):
            steps.append(dict(ADDED_APPROVAL))
            why.append(None)
        content = step.filled()
        content.pop("why", None)
        if step.questions:
            content["questions"] = [question.filled() for question in step.questions]
        steps.append(content)
        why.append(step.why)
    return {"steps": steps, "why": why}
