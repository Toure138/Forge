"""What a model may say of a request (spec 038, plan P1; FR-2, FR-14). `RecordFacts` is a tool that
is only described to it: closed facts, no text, and no field for a mode, a model nor a cost, so
nothing written in a request can choose them. The descriptions are read by the model."""

from pydantic import BaseModel, ConfigDict, Field

MAX_DELIVERABLES = 10


class RecordFacts(BaseModel):
    """Record what the request needs. Say what is asked, not how to do it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    needs_documents: bool = Field(
        description="Answering needs the documents of the organization: a contract, a policy, a "
        "report... false for a general question, a rewording, a translation or a text given in "
        "the request."
    )
    many_documents: bool = Field(
        description="More than three documents must be read, or all those of a kind. false when "
        "one fact of one document is enough."
    )
    synthesis: bool = Field(
        description="It asks to compare or to summarize several documents together."
    )
    several_criteria: bool = Field(
        description="It compares on two criteria or more, named in the request."
    )
    deliverables: int = Field(
        ge=0,
        le=MAX_DELIVERABLES,
        description="How many separate results are asked for: a table and a letter are 2, one "
        "answer is 1.",
    )
    dependent_steps: bool = Field(
        description="A later part needs the result of an earlier one: find, then write to those "
        "found."
    )
    calculation: bool = Field(description="A sum, an average, a count or another calculation.")
    file: bool = Field(description="A file is to be made: Excel, Word, PowerPoint.")
    web: bool = Field(description="It asks for something from the web, or gives a web address.")
    clear: bool = Field(
        description="What is expected is clear. false when the subject is named without saying "
        "what to find."
    )

    @property
    def several_steps(self) -> bool:
        return (
            self.deliverables > 1
            or self.dependent_steps
            or self.calculation
            or self.file
            or self.web
        )

    @property
    def contradictory(self) -> bool:
        """Several documents without needing any, or put together without being several."""
        return (self.many_documents and not self.needs_documents) or (
            self.synthesis and not self.many_documents
        )
