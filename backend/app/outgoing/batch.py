"""One text of a model, and as many emails as there are rows (spec 041, plan P5 and P6; FR-3 to
FR-7, FR-9).

`filled` puts the values of one row, and of that row only, in the places `{Column}` of the text:
the address, the name and the amount of an email always come from the same row. A text that already
holds a value proper to a row is refused as a whole: it would tell one person what is about another.

What is written in a document is data. A value is one line of plain text, without a link; an address
is used as it is written, with where it comes from, or its email is set aside. Nothing is corrected.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.agents.rag.numbers import CURRENCIES, Number, number_of, numbers_written
from app.calculation.process import Asked, CalculationResult
from app.calculation.recipe import Recipe
from app.calculation.values import key_of
from app.outgoing.addresses import domain_of, is_address, same, written_in
from app.result_files.content import seen
from app.schemas.emails import (
    MAX_BATCH,
    MAX_SUBJECT,
    MAX_TEXT,
    AsideReason,
    BatchProblem,
    EmailFlag,
    EmailOrigin,
    MailSendingMode,
)

MAX_VALUE: Final = 200  # characters of a cell that goes in an email
MOST_SUBJECT: Final = 200  # what a model may write: the values of a row come in addition
MOST_TEXT: Final = 5_000
_PLACE: Final = re.compile(r"\{([^{}\n]{1,120})\}")
_HTML: Final = re.compile(r"<[a-zA-Z/!][^<>]*>|&(?:[a-z]+|#[0-9]+);")
# What an email program makes a link of: a scheme, « www. », an address, or a bare domain.
_LINK: Final = re.compile(
    r"[a-z][a-z0-9+.-]{1,20}://\S+|\bwww\.\S+|\bmailto:\S+"
    r"|[\w.%+-]+@[\w-]+(?:\.[\w-]+)+"
    r"|(?P<bare>(?<![\w@.-])(?:[\w-]+\.)+(?P<end>[^\W\d_]{2,24})(?![\w-])(?P<path>[/:?#]\S*)?)",
    re.IGNORECASE,
)
# « J.Dupont » is a name, « Evil.COM » a site.
_ENDS: Final = frozenset(["com", "net", "org", "info", "biz", "io", "co", "eu", "fr", "app", "xyz"])
# « facture.pdf » is a file; not « site.example/facture.pdf ».
_FILES: Final = frozenset(["pdf", "doc", "docx", "odt", "xls", "xlsx", "ods", "csv", "ppt", "pptx"])


@dataclass(frozen=True)
class Rows:
    """The rows of a calculation. `total`: how many there are, shown or not. `ambiguous`: the cells
    of addresses (row, column) with a value that may be about someone else."""

    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...] = field(repr=False)
    total: int
    units: tuple[str | None, ...] = ()
    ambiguous: Collection[tuple[int, int]] = ()

    @classmethod
    def of(cls, made: CalculationResult) -> "Rows":
        view = made.result
        return cls(
            tuple(column.name for column in view.columns),
            view.rows,
            view.total,
            tuple(column.unit for column in view.columns),
            frozenset(made.ambiguous),
        )

    def place(self, name: str) -> int | None:
        """The column of this name; its unit may be told with it: « Montant (€) »."""
        wanted = key_of(name)
        for n, column in enumerate(self.columns):
            unit = self.units[n] if self.units else None
            if wanted in (key_of(column), key_of(f"{column} ({unit})") if unit else None):
                return n
        return None


@dataclass(frozen=True)
class Template:
    """What the model wrote. `rows` and `address_column`, or `recipients`."""

    subject: str
    text: str
    recipients: tuple[str, ...] = ()
    rows: Rows | None = None
    address_column: str = ""


@dataclass(frozen=True)
class Known:
    """`request`: all that the person wrote, and nothing else. `passages`: what they may read now.
    `facts`: where the numbers of the text may come from. `most`: emails of a batch. `own_text`: the
    person wrote the text themselves (spec 045): its links and its numbers are theirs."""

    request: str = field(repr=False)
    passages: Sequence[str] = field(default=(), repr=False)
    facts: str = field(default="", repr=False)
    most: int = MAX_BATCH
    own_text: bool = False


@dataclass(frozen=True)
class Email:
    """`missing`: what is left to fill, as it stands in the text. `numbers`: those that no source
    has. `odd`: a value is not of the kind that a rule expects (spec 045)."""

    to: str
    origin: EmailOrigin
    subject: str
    text: str
    missing: tuple[str, ...] = ()
    numbers: tuple[Decimal, ...] = ()
    odd: bool = False


@dataclass(frozen=True)
class Aside:
    """A row, or an address, that gives no email. `named`: what the person knows it by."""

    named: str
    reason: AsideReason


class Fixed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FixedTable(Fixed):
    """A table by what a person knows it by: a file replaced by another of the same name is still
    the same table."""

    knowledge_base_id: UUID
    name: str  # untrusted
    sheet: int


class FixedCalculation(Fixed):
    """What gives the rows again without a model (spec 045, plan P2). `place`: its task; `recipes`:
    of every calculation of the Mission, by task; `asked`: this one, with those it works on."""

    place: int
    recipes: dict[int, Recipe]
    asked: tuple[Asked, ...]
    tables: tuple[FixedTable, ...]
    columns: tuple[str, ...]
    units: tuple[str | None, ...]
    steps: tuple[str, ...]  # in sentences


class Basis(Fixed):
    """What a rule could be made of: the text with its places, and either a list of addresses or
    the rows of a calculation, as they were that day."""

    subject: str
    text: str
    recipients: tuple[str, ...] = ()
    calculation: FixedCalculation | None = None
    address_column: str = ""
    rows: tuple[tuple[str, ...], ...] = ()
    ambiguous: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class Batch:
    """`basis`: of emails that a rule could send the next time; `rule_id`: the one whose text this
    is (spec 045)."""

    emails: tuple[Email, ...] = field(repr=False)
    aside: tuple[Aside, ...] = field(repr=False)
    personal: bool  # each email has something of its own
    basis: Basis | None = field(default=None, repr=False)
    rule_id: UUID | None = None


def filled(template: Template, known: Known) -> Batch | BatchProblem:
    """The emails, or why there is none: the whole answer is then refused."""
    subject, text = one_way(template.subject, template.text)
    if seen(subject) != subject or seen(text) != text:
        return "hidden"
    if not subject or not text or len(subject) > MOST_SUBJECT or len(text) > MOST_TEXT:
        return "unreadable"
    common = _PLACE.sub(" ", f"{subject}\n{text}")
    if "{" in common or "}" in common:
        return "unknown_column"
    if _HTML.search(common):
        return "html"
    if not known.own_text and links_in(common, but=known.request):
        return "link"
    names = places_of(subject, text)
    if template.rows is None:
        if names:
            return "unknown_column"
        return _to_each(template.recipients, subject, text, known)
    if template.recipients:
        return "two_lists"
    return _by_row(template, template.rows, names, subject, text, common, known)


def one_way(subject: str, text: str) -> tuple[str, str]:
    """However they were typed."""
    return " ".join(subject.split()), _lines(text)


def places_of(subject: str, text: str) -> list[str]:
    """The names between braces, each once, in their order."""
    return list(dict.fromkeys(_PLACE.findall(f"{subject}\n{text}")))


def written_for(text: str, values: Mapping[str, str]) -> str:
    """`text` with these values in its places, and nothing else changed."""
    return _PLACE.sub(lambda found: values[found[1]], text)


def _to_each(
    recipients: Sequence[str], subject: str, text: str, known: Known
) -> Batch | BatchProblem:
    """The same text to addresses that the person wrote, or that are word for word in a source."""
    wanted = list({same(one.strip()): one.strip() for one in recipients if one.strip()}.values())
    if not wanted:
        return "no_recipient"
    if len(wanted) > known.most:
        return "too_many"
    by_person, by_document = written_in([known.request]), written_in(known.passages)
    numbers = _unknown_numbers(f"{subject}\n{text}", known)
    emails, aside = [], []
    for one in wanted:
        origin: EmailOrigin = "person" if same(one) in by_person else "document"
        if not is_address(one):
            aside.append(Aside(_named(one), "invalid_address"))
        elif same(one) not in by_person and same(one) not in by_document:
            aside.append(Aside(_named(one), "unknown_address"))
        else:
            to = by_person.get(same(one)) or by_document[same(one)]
            emails.append(Email(to, origin, subject, text, numbers=numbers))
    return Batch(tuple(emails), tuple(aside), personal=False)


def _by_row(
    template: Template,
    rows: Rows,
    names: Sequence[str],
    subject: str,
    text: str,
    common: str,
    known: Known,
) -> Batch | BatchProblem:
    column = rows.place(template.address_column)
    places = {name: rows.place(name) for name in names}
    if column is None or None in places.values():
        return "unknown_column"
    if _tells_a_row(common, rows, known.request):
        return "row_value"
    if rows.total > len(rows.rows):
        return "too_many"
    numbers = _unknown_numbers(common, known)
    emails, aside = [], []
    for n, cells in enumerate(rows.rows):
        found = _of_row(n, cells, column, places, subject, text, rows)
        if isinstance(found, Email):
            emails.append(replace(found, numbers=numbers))
        else:
            aside.append(Aside(_row_named(n, cells, column), found))
    if len(emails) > known.most:
        return "too_many"
    personal = any(place != column for place in places.values())
    return Batch(tuple(emails), tuple(aside), personal)


def _of_row(
    n: int,
    cells: Sequence[str],
    column: int,
    places: dict[str, int | None],
    subject: str,
    text: str,
    rows: Rows,
) -> Email | AsideReason:
    to = cells[column].strip()
    if not to:
        return "no_address"
    if not is_address(to):
        return "invalid_address"
    if (n, column) in rows.ambiguous:
        return "ambiguous"
    values: dict[str, str] = {}
    missing = []
    for name, place in places.items():
        assert place is not None
        value = cells[place].strip()
        if not value:
            value = empty_place(rows.columns[place])
            missing.append(value)
        elif not _is_safe(value) and place != column:
            return "unsafe_value"
        values[name] = value

    whole, title = written_for(text, values), written_for(subject, values)
    if len(whole) > MAX_TEXT or len(title) > MAX_SUBJECT:
        return "unsafe_value"
    return Email(to, "table", title, whole, tuple(dict.fromkeys(missing)))


def _lines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def empty_place(column: str) -> str:
    """« [Montant ?] »: what a person must fill before anything leaves."""
    name = " ".join(seen(column).replace("[", "(").replace("]", ")").split())
    return f"[{name[:60]} ?]"


def _is_safe(value: str) -> bool:
    return (
        len(value) <= MAX_VALUE
        and "\n" not in value
        and "\t" not in value
        and seen(value) == value
        and not _HTML.search(value)
        and not links_in(value)
    )


def links_in(text: str, *, but: str = "") -> list[str]:
    """What an email program would make a link of, except what is written in `but`."""
    allowed = set(_links(but))
    return [link for link in _links(text) if link not in allowed]


def _links(text: str) -> Iterator[str]:
    for found in _LINK.finditer(unicodedata.normalize("NFKC", text)):
        end = found["end"]
        if end and not end.islower() and end.lower() not in _ENDS:
            continue
        if end and not found["path"] and end.lower() in _FILES:
            continue
        yield found[0].casefold().rstrip(".,;:!?)»\"'")


def _tells_a_row(common: str, rows: Rows, request: str) -> bool:
    """Whether the text for everyone holds something that only some of the rows have, and that the
    person did not write."""
    words, asked = _spaced(common), _spaced(request)
    said = _numbers_of(common) - _numbers_of(request)
    for place in range(len(rows.columns)):
        cells = [row[place] for row in rows.rows]
        if len({key_of(cell) for cell in cells}) < 2:
            continue
        for cell in dict.fromkeys(cells):
            number = number_of(cell)
            if number is not None and number.value is not None:
                if number.value in said:
                    return True
                continue
            value = _spaced(cell).strip()
            if len(value) >= 3 and f" {value} " in words and f" {value} " not in asked:
                return True
    return False


def _spaced(text: str) -> str:
    """The words alone, without case nor marks, for a search of whole words."""
    return f" {' '.join(re.findall(r'\w+', text.casefold()))} "


def _numbers_of(text: str) -> set[Decimal]:
    return {number.value for number in numbers_written(text) if number.value is not None}


def _unknown_numbers(text: str, known: Known) -> tuple[Decimal, ...]:
    """The numbers of the text that neither the person nor a source gave (FR-9)."""
    if known.own_text:
        return ()
    given = _numbers_of(known.request) | _numbers_of(known.facts.replace("|", "\n"))
    found = {
        number.value: None
        for number in numbers_written(text)
        if number.value is not None and number.value not in given and _counts(number)
    }
    return tuple(found)


def _counts(number: Number) -> bool:
    """Not « deux exemplaires », « 2 jours »: an amount, a percentage, or a number of three
    digits."""
    value = number.value or Decimal(0)
    return number.unit.what in {*CURRENCIES, "%"} or abs(value) >= 100 or value % 1 != 0


def _named(text: str) -> str:
    return " ".join(seen(text).split())[:80]


def _row_named(n: int, cells: Sequence[str], column: int) -> str:
    """The first two values of the row that are not its address, else its number."""
    told = [_named(cell) for place, cell in enumerate(cells) if place != column and cell.strip()]
    return " · ".join(told[:2]) or f"ligne {n + 1}"


# --- what the person changes, and is told ---


class NotAnAddress(ValueError):
    pass


def corrected(email: Email, *, to: str, subject: str, text: str) -> Email:
    """`email` as the person wrote it: an address that they change is theirs (FR-10)."""
    to, subject = to.strip(), " ".join(seen(subject).split())
    text = seen(_lines(text))
    if not is_address(to):
        raise NotAnAddress
    origin: EmailOrigin = email.origin if to == email.to else "person"
    return replace(email, to=to, origin=origin, subject=subject, text=text, odd=False)


def told_of(
    emails: Sequence[Email],
    there: Sequence[bool],
    *,
    personal: bool,
    mode: MailSendingMode,
    domain: str | None,
    sender: str | None,
    recently: Callable[[Email], bool],
) -> list[tuple[EmailFlag, ...]]:
    """What to look at in each email that may leave (FR-9, FR-15); nothing for the others. `domain`:
    of the organization, else that of the `sender`."""
    kept = [email for email, here in zip(emails, there, strict=True) if here]
    addresses = Counter(same(email.to) for email in kept)
    texts = Counter((email.subject, email.text) for email in kept)
    ours = domain or (domain_of(sender) if sender else None)

    def flags(email: Email) -> tuple[EmailFlag, ...]:
        whole = f"{email.subject}\n{email.text}"
        written = _numbers_of(whole)
        found: dict[EmailFlag, bool] = {
            "forbidden": mode == "domain" and domain_of(email.to) != domain,
            "missing": any(place in whole for place in email.missing),
            "outside": ours is not None and domain_of(email.to) != ours,
            "twice": addresses[same(email.to)] > 1,
            "number": any(number in written for number in email.numbers),
            "identical": personal and texts[email.subject, email.text] > 1,
            "sent_recently": recently(email),
            "odd": email.odd,
        }
        return tuple(flag for flag, there in found.items() if there)

    return [flags(email) if here else () for email, here in zip(emails, there, strict=True)]


BLOCKING: Final[frozenset[EmailFlag]] = frozenset(["forbidden", "missing"])
