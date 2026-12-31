"""What a rule fixes, and whether an email is exactly what it allows (spec 045, plan P3; ADR-0035).

Pure: neither a base, a model nor the network. Nothing here trusts who filled the emails: `judged`
writes each one again from the rows, and lets leave only what it finds word for word, with values of
the kinds that the person chose. Any doubt waits for the click of the person.
"""

import hashlib
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Final
from uuid import UUID

from app.agents.rag.numbers import number_of
from app.calculation.sheet_reader import is_date
from app.outgoing.addresses import is_address, same
from app.outgoing.batch import (
    Basis,
    Batch,
    Email,
    Fixed,
    FixedCalculation,
    Known,
    Rows,
    Template,
    filled,
    one_way,
    places_of,
    written_for,
)
from app.schemas.email_rules import PlaceKind, RuleProblem

# More than one and a half times what usually leaves (FR-7), and one refusal out of ten.
UNUSUAL: Final = (3, 2)
REFUSED: Final = 10

_MAX_NAME: Final = 60
_NAME: Final = re.compile(r"[^\W\d_]+\.?(?:(?: |-|'|\u2019)[^\W\d_]+\.?){0,4}")
# The words of a name that are written small. Any other small word makes a sentence of it, for a
# person to read: « Merci de payer ». A script without capitals has nothing to compare.
_SMALL: Final = frozenset(
    (
        *("al", "ap", "ben", "bin", "bint", "da", "das", "de", "del", "della", "den", "der"),
        *("des", "di", "do", "dos", "du", "e", "el", "et", "i", "la", "las", "le", "los"),
        *("mac", "mint", "ould", "van", "von", "y", "zu"),
    )
)
_MAX_NUMBER: Final = 30
# What an email program may make a link of: a file name (« .zip » is a domain too), an IP address.
_LIKE_A_LINK: Final = re.compile(r"\.[^\W\d_]{2}|[0-9]+(?:\.[0-9]+){3}")
_REFERENCE: Final = re.compile(r"(?=[^0-9]*[0-9])[^\W_](?:[^\W_]|[-/._]){0,39}")


def is_of_kind(value: str, kind: PlaceKind) -> bool:
    """A sentence is of no kind: a cell cannot say anything in the name of the person."""
    value = value.strip()
    if kind == "name":
        return (
            len(value) <= _MAX_NAME
            and _NAME.fullmatch(value) is not None
            and not any(word.islower() and word not in _SMALL for word in value.split(" "))
        )
    if kind == "date":
        return is_date(value)
    if kind == "number":
        found = number_of(value) if len(value) <= _MAX_NUMBER else None
        # A unit with words that Forge does not know may be a sentence: « 75 € to pay to Paul ».
        return found is not None and found.value is not None and not found.unit.other
    return _REFERENCE.fullmatch(value) is not None and _LIKE_A_LINK.search(value) is None


def kind_of(values: Sequence[str]) -> PlaceKind:
    """The one to propose for these values: the first that takes them all, else a reference."""
    there = [value for value in values if value.strip()]
    kinds: tuple[PlaceKind, ...] = ("number", "date", "name")
    for kind in kinds:
        if there and all(is_of_kind(value, kind) for value in there):
            return kind
    return "reference"


class RuleContent(Fixed):
    """All that decides what leaves, encrypted (plan P1). `plan`: the fingerprint of the plan of the
    method with its answers; `kinds`: of each place of the text."""

    plan: str
    subject: str
    text: str
    kinds: dict[str, PlaceKind]
    recipients: tuple[str, ...] = ()
    calculation: FixedCalculation | None = None
    address_column: str = ""


@dataclass(frozen=True)
class ApprovedRule:
    """A rule that applies to a launch, as its person approved it."""

    id: UUID
    content: RuleContent = field(repr=False)


def rows_of(basis: Basis) -> Rows | None:
    one = basis.calculation
    if one is None:
        return None
    ambiguous = frozenset(basis.ambiguous)
    return Rows(one.columns, basis.rows, len(basis.rows), one.units, ambiguous)


def written(content: RuleContent, rows: Rows | None, most: int) -> Batch | RuleProblem:
    """The emails of this text, for these rows, without a model."""
    subject, text = one_way(content.subject, content.text)
    if set(places_of(subject, text)) != content.kinds.keys():
        return "kinds"
    return filled(
        Template(subject, text, content.recipients, rows, content.address_column),
        Known(request="\n".join(content.recipients), most=most, own_text=True),
    )


@dataclass(frozen=True)
class Judged:
    """`leave`: exactly what the rule allows; `soon`: these too, but written to too recently;
    `wait`: the others, for the click of the person."""

    leave: tuple[Email, ...] = field(repr=False)
    wait: tuple[Email, ...] = field(repr=False)
    soon: tuple[Email, ...] = field(repr=False)

    @property
    def count(self) -> int:
        """What this launch would send, by itself or after a click."""
        return len(self.leave) + len(self.wait)


def judged(
    emails: Sequence[Email],
    content: RuleContent,
    rows: Rows | None,
    *,
    allowed: Callable[[str], bool],
    soon: Callable[[str], bool],
) -> Judged:
    """FR-5, FR-6. `allowed`: by the organization, of an address; `soon`: whether it was written to
    too recently."""
    expected = _expected(content, rows)
    twice = Counter(same(email.to) for email in emails)
    leave: list[Email] = []
    wait: list[Email] = []
    early: list[Email] = []
    for email in emails:
        right = (email.to, email.subject, email.text) in expected and not email.missing
        if not right or twice[same(email.to)] > 1 or not allowed(email.to):
            wait.append(email if right or email.missing else replace(email, odd=True))
        elif soon(email.to):
            early.append(email)
        else:
            leave.append(email)
    return Judged(tuple(leave), tuple(wait), tuple(early))


def _expected(content: RuleContent, rows: Rows | None) -> set[tuple[str, str, str]]:
    """Every email that the rule allows for these rows, whole."""
    subject, text = one_way(content.subject, content.text)
    if rows is None:
        if content.calculation is not None or places_of(subject, text):
            return set()
        return {(to.strip(), subject, text) for to in content.recipients if is_address(to.strip())}
    column = rows.place(content.address_column)
    places = {name: rows.place(name) for name in content.kinds}
    if content.recipients or column is None or None in places.values():
        return set()
    found = set()
    for n, cells in enumerate(rows.rows):
        to = cells[column].strip()
        values = {name: cells[place].strip() for name, place in places.items() if place is not None}
        if not is_address(to) or (n, column) in rows.ambiguous:
            continue
        if all(is_of_kind(value, content.kinds[name]) for name, value in values.items()):
            found.add((to, written_for(subject, values), written_for(text, values)))
    return found


def is_unusual(count: int, before: Sequence[int]) -> bool:
    """More than one and a half times the average of the last sendings (FR-7)."""
    most, least = UNUSUAL
    return bool(before) and count * len(before) * least > sum(before) * most


def too_many_refused(refused: int, total: int) -> bool:
    return refused * REFUSED >= total and refused > 0


def same_calculation(content: RuleContent, made: Basis | None) -> bool:
    """Whether the rows come from what was approved: the same operations, files and columns."""
    fixed, now = content.calculation, None if made is None else made.calculation
    if fixed is None or now is None:
        return fixed is None and now is None
    return (now.asked, now.tables, now.columns, now.units) == (
        fixed.asked,
        fixed.tables,
        fixed.columns,
        fixed.units,
    )


def digest_of(*parts: str) -> str:
    """One fingerprint for these texts, whatever their borders."""
    told = b"".join(
        hashlib.sha256(part.encode("utf-8", "surrogatepass")).digest() for part in parts
    )
    return hashlib.sha256(told).hexdigest()
