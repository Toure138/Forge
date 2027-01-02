"""What a model may say of a request (spec 038, plan P1; FR-2, FR-14). `RecordFacts` is a tool that
is only described to it: closed facts, no text, and no field for a mode, a model nor a cost, so
nothing written in a request can choose them. The descriptions are read by the model.

Spec 040 (FR-8): the action that is asked of Forge itself, and its screen, in two closed lists."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.forge import ActionKind, Screen

MAX_DELIVERABLES = 10


class RecordFacts(BaseModel):
    """Record what the request needs. Say what is asked, not how to do it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    needs_documents: bool = Field(
        description="Answering needs the documents of the organization: a contract, a policy, a "
        "report, or what only its files can tell: its sales, expenses, payments, clients, rent... "
        "false for a general question, a greeting, a rewording, a translation, a text to write, "
        "figures given in the request, or what anyone could know without these files: a country, a "
        "town, its population, a definition, history."
    )
    many_documents: bool = Field(
        description="More than three documents must be read, or all those of a kind. false when "
        "one fact of one document is enough."
    )
    synthesis: bool = Field(
        description="It asks to compare or to summarize several documents together. false for a "
        "total or a chart of figures: sales by month, expenses by town."
    )
    several_criteria: bool = Field(
        description="It compares on two criteria or more, named in the request."
    )
    deliverables: int = Field(
        ge=0,
        le=MAX_DELIVERABLES,
        description="How many separate texts or files are to be written: a table and a letter are "
        "2. An answer is 1, even to several questions asked together: « what is the rent, and "
        "what is the total of March ».",
    )
    dependent_steps: bool = Field(
        description="A later part needs the result of an earlier one: find, then write to those "
        "found."
    )
    calculation: bool = Field(description="A sum, an average, a count or another calculation.")
    file: bool = Field(
        description="A file to keep is asked for, by its name: Excel, Word, PowerPoint, PDF, or "
        "« a file to download ». false for what an answer shows by itself: a chart, a diagram, a "
        "table, a schedule, a poster, a letter."
    )
    web: bool = Field(
        description="It says to search the web or a site, gives a web address, or asks for news or "
        "for today's state of something. false for what is generally known: a country, a "
        "population, a usual price, history."
    )
    regular: bool = Field(
        default=False,
        description="Forge must do this work again by itself, at regular dates: « every Monday, "
        "sum up the sales ». false when the regular dates are in what is asked about (« how much "
        "rent do we pay each month », « the sales of each week ») and for a thing done once.",
    )
    clear: bool = Field(
        description="What is expected is clear, even in a few words. false only when a subject is "
        "named without saying what to find or to do. Always true with an action."
    )
    action: ActionKind | Literal["none"] = Field(
        default="none",
        description="What the person tells this application to do, not to answer. launch: run "
        "something set up beforehand, by its name or usual purpose. ask_agent: ask an agent, named "
        "as such. make_workflow, make_agent: set one up to use again. find: only to get back to a "
        "discussion, a file, an agent or a workflow itself: « where is the file X ». open_screen: "
        "see or change a setting, a member, a right, a budget, a model, a connection, or delete "
        "something; also see, change or stop what Forge already does at regular dates "
        "(regular_tasks): « stop the Monday report ». none: all the rest, and when in doubt; "
        "always for a question whose answer is written in files, even in a named one (« what is "
        "the total in the file X », « what is the rent »), for a search on the web and for a text "
        "to write.",
    )
    screen: Screen | Literal["none"] = Field(default="none", description="For open_screen only.")

    @property
    def several_steps(self) -> bool:
        """Not a calculation alone: a question makes it too, on all the rows (spec 061). Nor several
        texts to write from nothing: one answer holds a letter and a message, or translations."""
        in_steps = self.deliverables > 1 or self.dependent_steps
        return self.file or self.web or (self.needs_documents and in_steps)

    @property
    def contradictory(self) -> bool:
        """Several documents without needing any."""
        return self.many_documents and not self.needs_documents
