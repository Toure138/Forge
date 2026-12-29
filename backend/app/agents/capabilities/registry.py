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
    PAGE_CHARACTERS,
    SUPPOSED_PAGES,
    estimated_readings,
    largest_call,
)
from app.agents.blocks.read import read_documents
from app.agents.blocks.search import find_documents
from app.agents.blocks.write import WRITING_ATTEMPTS, write_from
from app.core.authz import ORGANIZATION_PERMISSIONS, OrganizationPermission
from app.core.llm import ModelEntry
from app.schemas.workflows import MAX_WORKFLOW_DOCUMENTS

# What a task gives to those that wait for it.
Kind = Literal["documents", "notes", "text"]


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
    accepts=frozenset({"documents", "text"}),
    needs=frozenset({"documents"}),
    gives="notes",
    permission="knowledge_bases:use",
    cost=_reading,
    max_documents=MAX_WORKFLOW_DOCUMENTS,
    sends_out=False,
    run=read_documents,
)
WRITE: Final = Declaration(
    name="write",
    accepts=frozenset({"documents", "notes", "text"}),
    needs=frozenset({"documents", "notes", "text"}),
    gives="text",
    permission="agents:use",
    cost=lambda entry, documents: WRITING_ATTEMPTS * largest_call(entry),
    max_documents=None,
    sends_out=False,
    run=write_from,
)

Registry = Mapping[str, Declaration[Any]]
CAPABILITIES: Final[Registry] = MappingProxyType({d.name: d for d in (SEARCH, READ, WRITE)})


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
