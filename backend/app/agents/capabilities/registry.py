"""The registry of the capabilities (spec 033, FR-1 to FR-3; plan P1; ADR-0026, point 3).

A capability is written in code and tested. It declares what it receives and gives, the permission
it needs, the most it can cost, its limits, and whether it sends data out of Forge. Nothing has a
default value: `check`, called when Forge starts, refuses a declaration that leaves something out.
Nobody, neither a model nor a document, can add one: the mapping cannot be changed.

The workflows and the Missions run the same function, `run`, never a copy of it.
"""

from collections.abc import Callable, Mapping
from dataclasses import MISSING, dataclass, fields
from types import MappingProxyType
from typing import Any, Final, Literal, get_args

from app.agents.blocks.limits import (
    MAX_FAILURES,
    OUTPUT_TOKENS,
    PAGE_CHARACTERS,
    SUPPOSED_PAGES,
    estimated_readings,
    largest_call,
)
from app.agents.blocks.read import read_documents
from app.agents.blocks.search import find_documents
from app.agents.blocks.write import WRITING_ATTEMPTS, write_from
from app.calculation.recipe import Recipe
from app.core.authz import ORGANIZATION_PERMISSIONS, OrganizationPermission
from app.core.llm import ModelEntry, bounded, input_bytes, reserved_micros
from app.schemas.missions import MAX_OUTSIDE_ITEMS, MAX_TOOL_CALLS
from app.schemas.workflows import MAX_WORKFLOW_DOCUMENTS
from app.services.calculations import Calculations
from app.services.outside import Outside
from app.tool_servers.arguments import ProposedCalls
from app.web.engine import SEARCH_MICROS
from app.web.session import MAX_PAGES, WebSession

# What a task gives to those that wait for it.
Kind = Literal[
    "documents", "notes", "text", "tables", "calculation", "links", "pages", "items", "replies"
]

# Of the call that proposes a calculation, asked twice at most (spec 035, plan P4): the names of the
# columns and a few rows of each table, whatever their size.
RECIPE_ATTEMPTS: Final = 2
RECIPE_BYTES: Final = 60_000
# Of the call that writes the arguments of an external tool, asked twice at most (spec 044, P8).
CALLS_ATTEMPTS: Final = 2
CALLS_BYTES: Final = 60_000


class IncompleteDeclaration(Exception):
    """Forge must not start: a capability does not say all that its safety depends on."""


@dataclass(frozen=True, kw_only=True)
class Declaration[Run: Callable[..., Any]]:
    """`needs`: at least one of these must be received. `cost`: the most one task can cost on a
    model, in millionths of a dollar, for so many documents. `sends_out`: whether what it receives
    leaves Forge, the usual call to the model of the run aside."""

    name: str
    accepts: frozenset[Kind]
    needs: frozenset[Kind]
    gives: Kind
    permission: OrganizationPermission
    cost: Callable[[ModelEntry, int], int]
    max_documents: int | None  # None: it opens none
    sends_out: bool
    run: Run


def _reading(entry: ModelEntry, documents: int) -> int:
    """Each document supposed `SUPPOSED_PAGES` long, and two failed readings at their most."""
    if documents == 0:
        return 0
    shares = [SUPPOSED_PAGES * PAGE_CHARACTERS] * documents
    return estimated_readings(entry, shares) + MAX_FAILURES * largest_call(entry)


def _recipe(entry: ModelEntry, documents: int) -> int:
    size = RECIPE_BYTES + input_bytes([], [Recipe])
    return RECIPE_ATTEMPTS * reserved_micros(bounded(entry, OUTPUT_TOKENS), size)


def _calls(entry: ModelEntry, documents: int) -> int:
    size = CALLS_BYTES + input_bytes([], [ProposedCalls])
    return CALLS_ATTEMPTS * reserved_micros(bounded(entry, OUTPUT_TOKENS), size)


SEARCH: Final = Declaration(
    name="search",
    accepts=frozenset({"text"}),
    needs=frozenset(),
    gives="documents",
    permission="knowledge_bases:use",
    cost=lambda entry, documents: 0,
    max_documents=MAX_WORKFLOW_DOCUMENTS,
    sends_out=False,
    run=find_documents,
)
READ: Final = Declaration(
    name="read",
    accepts=frozenset({"documents", "pages", "items", "replies", "text"}),
    needs=frozenset({"documents", "pages", "items", "replies"}),
    gives="notes",
    permission="knowledge_bases:use",
    cost=_reading,
    max_documents=MAX_WORKFLOW_DOCUMENTS,
    sends_out=False,
    run=read_documents,
)
TABLE: Final = Declaration(
    name="table",
    accepts=frozenset({"documents", "replies"}),
    needs=frozenset({"documents", "replies"}),
    gives="tables",
    permission="knowledge_bases:use",
    cost=lambda entry, documents: 0,
    max_documents=MAX_WORKFLOW_DOCUMENTS,
    sends_out=False,
    run=Calculations.tables,
)
# The model says which operations to make; Forge checks them, then calculates without it.
CALCULATE: Final = Declaration(
    name="calculate",
    accepts=frozenset({"tables", "calculation"}),
    needs=frozenset({"tables", "calculation"}),
    gives="calculation",
    permission="agents:use",
    cost=_recipe,
    max_documents=None,
    sends_out=False,
    run=Calculations.calculate,
)
WRITE: Final = Declaration(
    name="write",
    accepts=frozenset({"documents", "pages", "items", "replies", "notes", "text", "calculation"}),
    needs=frozenset({"documents", "pages", "items", "replies", "notes", "text", "calculation"}),
    gives="text",
    permission="agents:use",
    cost=lambda entry, documents: WRITING_ATTEMPTS * largest_call(entry),
    max_documents=None,
    sends_out=False,
    run=write_from,
)
# The web (spec 037). It receives nothing but its own words: nothing read can reach the engine
# without being shown.
WEB_SEARCH: Final = Declaration(
    name="web_search",
    accepts=frozenset(),
    needs=frozenset(),
    gives="links",
    permission="web:use",
    cost=lambda entry, documents: SEARCH_MICROS,
    max_documents=None,
    sends_out=True,
    run=WebSession.search,
)
# Its links are optional: the person may have written the addresses.
WEB_READ: Final = Declaration(
    name="web_read",
    accepts=frozenset({"links"}),
    needs=frozenset(),
    gives="pages",
    permission="web:use",
    cost=lambda entry, documents: 0,
    max_documents=MAX_PAGES,
    sends_out=True,
    run=WebSession.open,
)
# The person's own mail and calendar (spec 044). They receive nothing: their words, their period and
# their number are in the approved plan, and nothing read can change them (FR-5).
MAIL: Final = Declaration(
    name="mail",
    accepts=frozenset(),
    needs=frozenset(),
    gives="items",
    permission="mail:connect",
    cost=lambda entry, documents: 0,
    max_documents=MAX_OUTSIDE_ITEMS,
    sends_out=False,
    run=Outside.emails,
)
CALENDAR: Final = Declaration(
    name="calendar",
    accepts=frozenset(),
    needs=frozenset(),
    gives="items",
    permission="calendar:connect",
    cost=lambda entry, documents: 0,
    max_documents=MAX_OUTSIDE_ITEMS,
    sends_out=False,
    run=Outside.events,
)
# An external tool sends out even when it only reads: its arguments leave (ADR-0033, point 1).
TOOL: Final = Declaration(
    name="tool",
    accepts=frozenset({"documents", "pages", "items", "replies", "notes", "text", "calculation"}),
    needs=frozenset(),
    gives="replies",
    permission="agents:use",
    cost=_calls,
    max_documents=MAX_TOOL_CALLS,
    sends_out=True,
    run=Outside.call,
)
WEB: Final = frozenset({WEB_SEARCH.name, WEB_READ.name})
PERSONAL: Final = frozenset({MAIL.name, CALENDAR.name})
SERVICES: Final = PERSONAL | {TOOL.name}
# Those that send out only what they show first, with the label of all that was read to write it
# (`mission/web.py`, `mission/services.py`). Any other one that sends out receives public texts
# only.
SHOWN_FIRST: Final = WEB | {TOOL.name}
# What only the approved plan may open: a revision is written by a model that has read (spec 044,
# FR-6 bis).
APPROVED_ONLY: Final = SERVICES

Registry = Mapping[str, Declaration[Any]]
CAPABILITIES: Final[Registry] = MappingProxyType(
    {
        d.name: d
        for d in (
            *(SEARCH, READ, TABLE, CALCULATE, WRITE, WEB_SEARCH, WEB_READ),
            *(MAIL, CALENDAR, TOOL),
        )
    }
)


def check(registry: Registry) -> None:
    """`IncompleteDeclaration` unless every capability says everything, with values of the lists
    we know."""
    kinds = frozenset(get_args(Kind))
    for name, declared in registry.items():
        given = {
            field.name: getattr(declared, field.name, MISSING) for field in fields(Declaration)
        }
        documents = given["max_documents"]
        wrong = [
            field
            for field, right in {
                "name": given["name"] == name,
                "accepts": _kinds(given["accepts"], kinds),
                "needs": _kinds(given["needs"], given["accepts"]),
                "gives": any(given["gives"] == kind for kind in kinds),
                "permission": any(given["permission"] == p for p in ORGANIZATION_PERMISSIONS),
                "cost": callable(given["cost"]),
                "max_documents": documents is None
                or (type(documents) is int and 0 < documents <= MAX_WORKFLOW_DOCUMENTS),
                "sends_out": type(given["sends_out"]) is bool,
                "run": callable(given["run"]),
            }.items()
            if not right
        ]
        if wrong:
            raise IncompleteDeclaration(f"capability {name!r}: {', '.join(wrong)}")


def _kinds(given: Any, allowed: Any) -> bool:
    return isinstance(given, frozenset) and isinstance(allowed, frozenset) and given <= allowed
