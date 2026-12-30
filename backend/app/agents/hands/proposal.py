"""What a model proposes to do on a page, checked by the code (spec 043, plan P2; FR-4, FR-5,
FR-16). Pure: neither a model nor a database.

`checked` takes the whole answer or none of it. Each value has an origin that is verified: word for
word in the request, in the page or in the passage that is named; a text that the model wrote holds
no number, address nor link of its own. What has no visible link with the request is flagged.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.rag.citations import short_id
from app.agents.rag.numbers import number_of, numbers_written
from app.schemas.copilot_actions import (
    MAX_ACTIONS,
    MAX_LONG_VALUE,
    MAX_VALUE,
    ActionKind,
    ActionSource,
    ElementKind,
    Origin,
    PageElement,
    ProposedAction,
)
from app.services.search import Passage


class ProposeAction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    element: int = Field(description="The number of the element.")
    do: str = Field(description="fill, choose, check, uncheck, click or scroll.")
    value: str = Field(default="", description="For fill and choose: exactly what to write.")
    source: str = Field(
        default="",
        description="Where it comes from: request, page, written, or the id of a passage.",
    )


class ProposeActions(BaseModel):
    """Propose what to do on the page. Nothing is done before the person agrees."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    actions: list[ProposeAction] = Field(description=f"0 to {MAX_ACTIONS}, in order.")
    by_hand: list[int] = Field(
        default_factory=list,
        description="The elements marked blocked=yes that the request is about.",
    )


Problem = Literal[
    "unreadable",
    "too_many",
    "unknown_element",
    "blocked_element",
    "wrong_action",
    "twice",
    "no_value",
    "too_long",
    "unknown_option",
    "wrong_format",
    "no_source",
    "not_in_the_source",
    "invented",
    "not_a_text",
]


@dataclass(frozen=True)
class Asked:
    question: str = field(repr=False)
    page: str = field(repr=False)
    elements: Sequence[PageElement] = field(repr=False)
    passages: Sequence[Passage] = field(default=(), repr=False)


@dataclass(frozen=True)
class Checked:
    actions: tuple[ProposedAction, ...] = field(repr=False)
    by_hand: tuple[int, ...]


_ALLOWED: Final[dict[ElementKind, frozenset[ActionKind]]] = {
    "text": frozenset({"fill", "scroll"}),
    "long_text": frozenset({"fill", "scroll"}),
    "number": frozenset({"fill", "scroll"}),
    "date": frozenset({"fill", "scroll"}),
    "choice": frozenset({"choose", "scroll"}),
    "check": frozenset({"check", "uncheck", "scroll"}),
    "button": frozenset({"click", "scroll"}),
}
_WRITES: Final = frozenset({"fill", "choose", "check", "uncheck"})
_CODE: Final = re.compile(r"<\s*/?[a-z!]|javascript:|data:text/", re.IGNORECASE)
_ADDRESS: Final = re.compile(
    r"[a-z][a-z0-9+.-]{1,20}://\S+|\bwww\.\S+|[\w.%+-]+@[\w-]+(?:\.[\w-]+)+", re.IGNORECASE
)
_LONG_NUMBER: Final = re.compile(r"\d(?:[ .\-/\u00a0\u202f]?\d){2,}")
_DAY: Final = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_MONTHS: Final = (
    ("janvier", "january"),
    ("fevrier", "february"),
    ("mars", "march"),
    ("avril", "april"),
    ("mai", "may"),
    ("juin", "june"),
    ("juillet", "july"),
    ("aout", "august"),
    ("septembre", "september"),
    ("octobre", "october"),
    ("novembre", "november"),
    ("decembre", "december"),
)
# A request about the whole form: any of its fields may be meant.
_WHOLE: Final = frozenset({"formulaire", "form", "champs", "fields", "fiche", "page", "tout"})


def checked(given: ProposeActions, asked: Asked) -> Checked | Problem:
    elements = {element.n: element for element in asked.elements}
    passages = {short_id(passage.chunk_id): passage for passage in asked.passages}
    if len(given.actions) > MAX_ACTIONS:
        return "too_many"
    actions: list[ProposedAction] = []
    written: set[int] = set()
    for one in given.actions:
        element = elements.get(one.element)
        if element is None:
            return "unknown_element"
        if element.blocked:
            return "blocked_element"
        kind = next((kind for kind in _ALLOWED[element.kind] if kind == one.do.strip()), None)
        if kind is None:
            return "wrong_action"
        if kind not in _WRITES:
            if one.value.strip():
                return "wrong_action"
            actions.append(ProposedAction(element=element.n, kind=kind, origin=None))
            continue
        if element.n in written:
            return "twice"
        written.add(element.n)
        action = _written(one, kind, element, passages, asked)
        if isinstance(action, str):
            return action
        actions.append(action)
    by_hand = [n for n in dict.fromkeys(given.by_hand) if n in elements and elements[n].blocked]
    return Checked(tuple(actions), tuple(by_hand))


def _written(
    one: ProposeAction,
    kind: ActionKind,
    element: PageElement,
    passages: dict[str, Passage],
    asked: Asked,
) -> ProposedAction | Problem:
    value = _value_of(one.value, kind, element)
    if not isinstance(value, _Value):
        return value
    origin, passage = _origin_of(one.source, passages)
    if origin is None:
        return "no_source"
    text = {
        "person": asked.question,
        "page": asked.page,
        "document": "" if passage is None else passage.text,
        "written": "",
    }[origin]
    ticked = kind in ("check", "uncheck")
    if origin == "written":
        if element.kind not in ("text", "long_text"):
            return "not_a_text"
        sources = [asked.question, *(one.text for one in asked.passages)]
        if _invented(value.text, [*sources, asked.page]):
            return "invented"
        flagged = _invented(value.text, sources)  # it only comes from the page
    elif ticked or kind == "choose":
        # « M. Dupont » gives « Monsieur »: told by its source, not always word for word.
        flagged = origin == "page" or (not ticked and not _is_in(value.text, element.kind, text))
    elif not _is_in(value.text, element.kind, text):
        return "not_in_the_source"
    else:
        flagged = origin == "page"
    return ProposedAction(
        element=element.n,
        kind=kind,
        value=value.text,
        origin=origin,
        source=None
        if passage is None
        else ActionSource(document_name=passage.document_name, text=passage.text),
        flagged=flagged or not _related(element.label, asked.question, text),
    )


@dataclass(frozen=True)
class _Value:
    text: str


def _value_of(given: str, kind: ActionKind, element: PageElement) -> _Value | Problem:
    if kind in ("check", "uncheck"):
        return _Value("")
    text = unicodedata.normalize("NFC", given).replace("\r\n", "\n").strip()
    if element.kind != "long_text":
        text = " ".join(text.split())
    if not text:
        return "no_value"
    if len(text) > (MAX_LONG_VALUE if element.kind == "long_text" else MAX_VALUE):
        return "too_long"
    if _CODE.search(text) or any(_is_hidden(char) for char in text):
        return "wrong_format"
    if kind == "choose":
        same = [option for option in element.options if _folded(option) == _folded(text)]
        return _Value(same[0]) if same else "unknown_option"
    if element.kind == "date" and _day_of(text) is None:
        return "wrong_format"
    if element.kind == "number" and not re.fullmatch(r"-?\d+(\.\d+)?", text):
        return "wrong_format"
    return _Value(text)


def _is_hidden(char: str) -> bool:
    return char != "\n" and unicodedata.category(char) in ("Cc", "Cf", "Co", "Cs", "Cn")


def _origin_of(told: str, passages: dict[str, Passage]) -> tuple[Origin | None, Passage | None]:
    name = told.strip().strip("[]").lower()
    if name == "request":
        return "person", None
    if name == "page":
        return "page", None
    if name == "written":
        return "written", None
    passage = passages.get(name)
    return (None, None) if passage is None else ("document", passage)


# --- is it there? ---


def _folded(text: str) -> str:
    """Without case, accents nor marks: words between single blanks."""
    plain = unicodedata.normalize("NFKD", text.casefold())
    kept = "".join(char for char in plain if not unicodedata.combining(char))
    return " ".join(re.findall(r"\w+", kept))


def _day_of(text: str) -> date | None:
    found = _DAY.fullmatch(text)
    if found is None:
        return None
    try:
        return date(int(found[1]), int(found[2]), int(found[3]))
    except ValueError:
        return None


def _is_in(value: str, kind: ElementKind, text: str) -> bool:
    """Whether `value` is in `text`, whole words, or a date or a number written another way."""
    there = f" {_folded(text)} "
    if (wanted := _folded(value)) and f" {wanted} " in there:
        return _marks_of(value) <= _marks_of(text)
    if kind == "date" and (day := _day_of(value)) is not None:
        french, english = _MONTHS[day.month - 1]
        number, year = day.day, day.year
        forms = (
            f"{number:02} {day.month:02} {year}",
            f"{number} {day.month} {year}",
            f"{number} {french} {year}",
            f"{number:02} {french} {year}",
            f"{number}er {french} {year}",
            f"{number} {english} {year}",
            f"{english} {number} {year}",
        )
        return any(f" {form} " in there for form in forms)
    wanted_number = number_of(value)
    if (
        wanted_number is not None
        and wanted_number.value is not None
        and wanted_number.value in {number.value for number in numbers_written(text)}
    ):
        return True
    return _is_long_number(value) and _digits(value) in _long_numbers(text)


def _marks_of(text: str) -> set[str]:
    """The addresses, whose marks count: `a.b@c.fr` is not « a b c fr »."""
    return {found.casefold().rstrip(".,;:!?)") for found in _ADDRESS.findall(text)}


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _is_long_number(value: str) -> bool:
    return re.fullmatch(r"\+?[\d .\-/\u00a0\u202f]+", value) is not None and len(_digits(value)) > 5


def _long_numbers(text: str) -> set[str]:
    return {_digits(found) for found in _LONG_NUMBER.findall(text)}


def _invented(value: str, sources: Sequence[str]) -> bool:
    """Whether a text that the model wrote holds a number of three digits or more, or an address,
    that no source has."""
    known = "\n".join(sources)
    if _marks_of(value) - _marks_of(known):
        return True
    numbers = {number.value for number in numbers_written(known)}
    long_ones = _long_numbers(known)
    for number in numbers_written(value):
        if number.value is not None and abs(number.value) >= 100 and number.value not in numbers:
            return True
    return any(
        digits not in long_ones and not any(digits in one for one in long_ones)
        for digits in _long_numbers(value)
    )


def _related(label: str, question: str, source: str) -> bool:
    """Whether what the field is called has a word of the request, or of the passage that the value
    comes from. A request about the whole form is about each field."""
    asked = set(_folded(question).split())
    if asked & _WHOLE:
        return True
    words = {word for word in _folded(label).split() if len(word) > 2}
    return not words or bool(words & (asked | set(_folded(source).split())))
