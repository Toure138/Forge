"""The numbers of a cell and of a passage, to compare them (spec 027, plan P3; FR-5, FR-6, AC-3).

A chart shows a number of the answer only if its source has the same one. So a number is read
exactly (`Decimal`, never a float), and never guessed: `1,234` has two readings, hence no value.

Two units agree if no part of one contradicts the other: a missing part says nothing, except for
the scale (`k€`, `M€`), always the same on both sides: « 1,2 » is never « 1,2 million ». The words
known are a closed list. Another word counts as no unit in a passage; in a cell it stays the unit.
"""

import re
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import cached_property
from typing import Final, Literal

from app.agents.rag.tables import Table, read_tables

MAX_LENGTH: Final = 60
MAX_DIGITS: Final = 15
MAX_UNIT_LENGTH: Final = 24
MAX_HEADER_LENGTH: Final = 200
MAX_TIMES: Final = 200  # a value is looked for in one passage: beyond, not read

Slot = Literal["what", "scale", "tax", "per"]


@dataclass(frozen=True)
class Unit:
    what: str | None = None  # a currency, a percentage, a duration, a measure, or an unknown word
    scale: str | None = None
    tax: str | None = None
    per: str | None = None
    other: str = ""  # as written, when it holds unknown words: `€ par bail`


NO_UNIT: Final = Unit()


@dataclass(frozen=True)
class Number:
    value: Decimal | None  # None: it can be read in two ways
    unit: Unit


_SIGNS: Final = "$£¥€¢\u20a0-\u20cf"
_SCALES: Final = {"k": "k", "K": "k", "M": "M", "Md": "Md", "Mds": "Md"}  # `m` is a metre
_CODES: Final = {
    **{"EUR": "€", "USD": "$", "GBP": "£", "CHF": "CHF", "MAD": "MAD", "DH": "MAD", "DHS": "MAD"},
    **{"FCFA": "XOF", "XOF": "XOF", "XAF": "XAF", "CAD": "CAD", "AUD": "AUD", "JPY": "¥"},
}
CURRENCIES: Final = frozenset((*_CODES.values(), "$", "¢"))
_PERIODS: Final = {
    "year": "an ans année années year years",
    "quarter": "trimestre trimestres quarter quarters",
    "month": "mois month months",
    "week": "semaine semaines week weeks",
    "day": "jour jours day days j",
    "hour": "heure heures hour hours h",
    "minute": "minute minutes min",
}
_MEASURES: Final = ("km²", "m²", "m³", "ha", "km", "m", "cm", "mm", "kg", "g", "t", "kwh", "mwh")
_AFTER_PER: Final = frozenset((*_PERIODS, *_MEASURES))
_WORDS: Final[dict[str, tuple[Slot, str]]] = {
    **{code.lower(): ("what", what) for code, what in _CODES.items()},
    **dict.fromkeys(("euro", "euros"), ("what", "€")),
    **dict.fromkeys(("dollar", "dollars"), ("what", "$")),
    **dict.fromkeys(("dirham", "dirhams"), ("what", "MAD")),
    **dict.fromkeys(("centime", "centimes", "cent", "cents", "¢"), ("what", "¢")),
    **dict.fromkeys(("%", "pour cent", "pourcent", "percent", "per cent"), ("what", "%")),
    **dict.fromkeys(("point", "points", "pt", "pts"), ("what", "point")),
    "‰": ("what", "‰"),
    "f cfa": ("what", "XOF"),
    **{word: ("what", period) for period, words in _PERIODS.items() for word in words.split()},
    **{measure: ("what", measure) for measure in _MEASURES},
    **{"m2": ("what", "m²"), "m3": ("what", "m³"), "km2": ("what", "km²")},
    **dict.fromkeys(("millier", "milliers", "mille", "thousand"), ("scale", "k")),
    **dict.fromkeys(("million", "millions"), ("scale", "M")),
    **dict.fromkeys(("milliard", "milliards"), ("scale", "Md")),
    # 10^9 in English, 10^12 in French.
    **dict.fromkeys(("billion", "billions", "bn"), ("scale", "billion")),
    **dict.fromkeys(("dizaine", "dizaines"), ("scale", "dizaine")),
    **dict.fromkeys(("centaine", "centaines"), ("scale", "centaine")),
    **dict.fromkeys(("ht", "hors taxe", "hors taxes"), ("tax", "HT")),
    **dict.fromkeys(("ttc", "toutes taxes comprises"), ("tax", "TTC")),
    **dict.fromkeys(("annuel", "annuelle", "annuels", "annuelles", "annual"), ("per", "year")),
    **dict.fromkeys(
        ("mensuel", "mensuelle", "mensuels", "mensuelles", "monthly"), ("per", "month")
    ),
}
_LINKS: Final = frozenset(("de", "d", "des", "en", "of", "in", "'", "\u2019", "(", ")"))
# What a header says without brackets: « Montant HT k€ », but not « Loyer du mois ».
_CLEAR: Final = frozenset((*_CODES.values(), "%", "‰"))

_TOKEN: Final = re.compile(
    r"(?i:pour cent|per cent|hors taxes?|toutes taxes comprises|f cfa)(?!\w)"
    r"|(?:k?m)[23](?!\w)|['\u2019]?000s?(?!\w)"
    rf"|[{_SIGNS}](?:k|K|m|M|bn|Md)(?!\w)|[^\W\d_]*[{_SIGNS}]|[^\W\d_]+|\S"
)
_CODED: Final = re.compile(rf"(k|K|M|Mds?)({'|'.join(_CODES)})")
_OPENING: Final = re.compile(r"[(\[]|(?:^| )(?:en|in) ")
_APPROXIMATE: Final = frozenset(("environ", "env", "approx", "about", "around"))
_BLANKS: Final = str.maketrans(dict.fromkeys("\u00a0\u202f\u2009", " "))

# Groups of three, all with the same separator, then a decimal sign that is another one; or digits.
_DIGITS: Final = (
    r"[0-9]{1,3}(?P<by>[ .,])[0-9]{3}(?:(?P=by)[0-9]{3})*(?![0-9])(?:(?!(?P=by))[.,][0-9]+)?"
    r"|[0-9]+(?:[.,][0-9]+)?"
)
_BETWEEN: Final = r"[^0-9=\u00d7*+\u2212|]{0,30}?"
_OPERATION: Final = re.compile(
    # Of two numbers: not the end of a longer one.
    r"(?<![\u00d7x+\u2212])(?<![\u00d7x+\u2212] )(?<![\w.,])"
    rf"(?P<one>{_DIGITS.replace('by', 'by1')}){_BETWEEN} ?(?P<sign>[\u00d7x*+\u2212\u2013-])"
    rf" ?(?P<other>{_DIGITS.replace('by', 'by2')}){_BETWEEN} ?= ?"
    rf"(?P<result>{_DIGITS.replace('by', 'by3')})(?![0-9])"
)
_TIMES: Final = 366  # days, months, people: how many times
# « Durée : six mois. »: a contract writes its durations in letters, an answer in digits.
_IN_LETTERS: Final = {
    word: str(value)
    for value, words in {
        1: "un une one",
        2: "deux two",
        3: "trois three",
        4: "quatre four",
        5: "cinq five",
        6: "six",
        7: "sept seven",
        8: "huit eight",
        9: "neuf nine",
        10: "dix ten",
        11: "onze eleven",
        12: "douze twelve",
        14: "quatorze fourteen",
        15: "quinze fifteen",
        18: "dix-huit eighteen",
        20: "vingt twenty",
        24: "vingt-quatre twenty-four",
        30: "trente thirty",
        36: "trente-six thirty-six",
        48: "quarante-huit forty-eight",
        60: "soixante sixty",
        90: "quatre-vingt-dix ninety",
    }.items()
    for word in words.split()
}
_DURATION: Final = re.compile(
    rf"(?<![\w-])(?P<count>{'|'.join(sorted(_IN_LETTERS, key=len, reverse=True))})(?P<unit> "
    r"(?:mois|ans?|ann\u00e9es?|trimestres?|semestres?|semaines?|jours?|heures?|minutes?"
    r"|months?|years?|quarters?|weeks?|days?|hours?)\b)",
    re.IGNORECASE,
)
_ONLY_DIGITS: Final = str.maketrans("", "", " .,-")
_ONLY_SEPARATORS: Final = str.maketrans("", "", "0123456789")
_AMBIGUOUS: Final = re.compile(r"[1-9][0-9]{0,2}[.,][0-9]{3}")
_UNIT_SIGNS: Final = rf"(?:(?:k?m)[23](?!\w)|[^\W\d_]|[{_SIGNS}%‰/().'\u2019 ])"
_CELL: Final = re.compile(
    rf"([+\-\u2212]?) ?((?:[^\W\d_]{{0,4}}[{_SIGNS}]|[A-Z]{{2,4}})?) ?((?:{_DIGITS}))"
    rf"((?:(?! *[.')\u2019]){_UNIT_SIGNS}+)?)"
)


def number_of(text: str) -> Number | None:
    """The number that a whole cell of an answer is, if it is one."""
    if len(text) > MAX_LENGTH:
        return None
    found = _CELL.fullmatch(text.translate(_BLANKS).strip(" "))
    if found is None:
        return None
    sign, before, digits, _, after = found.groups()
    is_number, value = _value_of(digits)
    unit = _unit_of_cell(before, after) if is_number else None
    if unit is None:
        return None
    return Number(-value if value is not None and sign in ("-", "\u2212") else value, unit)


def _value_of(digits: str) -> tuple[bool, Decimal | None]:
    """Whether `digits` is a number, and its value if there is only one reading."""
    separators = digits.translate(_ONLY_SEPARATORS)
    if _AMBIGUOUS.fullmatch(digits):
        return True, None
    is_decimal = separators[-1:] in (".", ",") and separators.count(separators[-1]) == 1
    whole, _, rest = digits.rpartition(separators[-1]) if is_decimal else (digits, "", "")
    whole = whole.translate(_ONLY_DIGITS)
    # A longer one is a code, not an amount. The decimals say nothing of it: a rate may have many.
    if len(whole) > MAX_DIGITS:
        return False, None
    if len(whole) > 1 and whole.startswith("0"):
        return False, None
    return True, Decimal(f"{whole}.{rest}" if rest else whole)


def worked_out(text: str) -> Iterator[Decimal]:
    """The results of the operations written whole in a line, `80 000 FCFA * 12 = 960 000 FCFA`,
    when they are right; with the small whole number of a product, which no source writes."""
    for found in _OPERATION.finditer(text.translate(_BLANKS)):
        one, other, result = (_value_of(found[name])[1] for name in ("one", "other", "result"))
        if one is None or other is None or result is None:
            continue
        is_product = found["sign"] in "\u00d7x*"
        right = one * other if is_product else one + (other if found["sign"] == "+" else -other)
        if right == result:
            yield result
            if is_product and other <= _TIMES and other == other.to_integral_value():
                yield other


def _unit_of_cell(before: str, after: str) -> Unit | None:
    parts = _parts_of(before)
    written = after.strip(" .")
    tokens = [token[0] for token in _TOKEN.finditer(written)]
    if (before and "what" not in parts) or len(written) > MAX_UNIT_LENGTH:
        return None
    if any(token.lower() in _APPROXIMATE or token[0].isnumeric() for token in tokens):
        return None
    is_stuck = tokens and not after.startswith(" ")
    if is_stuck and tokens[0] != "/" and not _parts_of(tokens[0]):  # `1er`
        return None
    _, holds_unknown = _collect(written, 0, parts)
    if holds_unknown:
        other = " ".join(written.lower().split())
        return Unit(parts.get("what", other), *_after_what(parts), other)
    return _unit(parts)


def units_agree(one: Unit, other: Unit) -> bool:
    """FR-6: see the start of the module."""
    if one.scale != other.scale:
        return False
    pairs = ((one.what, other.what), (one.tax, other.tax), (one.per, other.per))
    return all(a is None or b is None or a == b for a, b in pairs)


def completed(unit: Unit, header: Unit) -> Unit:
    """The unit of a number under `header`: « 1 200 » under « Montant (k€) »."""
    if unit.what is not None:
        header = Unit(tax=header.tax, per=header.per)
    return Unit(
        unit.what or header.what,
        unit.scale or header.scale,
        unit.tax or header.tax,
        unit.per or header.per,
        unit.other,
    )


def unit_of_header(text: str) -> Unit:
    """The known unit that a header, or the name of a row, gives to its numbers."""
    text = text[:MAX_HEADER_LENGTH].translate(_BLANKS)
    parts: _Parts = {}
    for opening in _OPENING.finditer(text):
        _collect(text, opening.end(), parts, stops=True)
    _collect(text, 0, parts, only_clear=True)
    return _unit(parts)


def unit_given(header: Unit, name: Unit) -> Unit | None:
    """The unit that the header and the name of the row give together; None if they disagree."""
    if NO_UNIT in (header, name):
        return header if name == NO_UNIT else name
    if name.scale is not None and name.scale != header.scale:
        return None
    if not units_agree(header, replace(name, scale=header.scale)):
        return None
    return completed(completed(name, Unit(scale=header.scale)), header)


_Parts = dict[Slot, str]


def _unit(parts: _Parts) -> Unit:
    return Unit(parts.get("what"), *_after_what(parts))


def _after_what(parts: _Parts) -> tuple[str | None, str | None, str | None]:
    return parts.get("scale"), parts.get("tax"), parts.get("per")


def _collect(
    text: str, at: int, parts: _Parts, *, stops: bool = False, only_clear: bool = False
) -> tuple[int, bool]:
    """Adds to `parts` the units written in `text` from `at`: up to the first unknown word if
    `stops`. Where the last one ends, and whether there are unknown words."""
    end, holds_unknown, is_after_per = at, False, False
    for token in _TOKEN.finditer(text, at):
        word = token[0].lower()
        if word in ("/", "par", "per"):
            is_after_per = True
            continue
        if word in _LINKS:
            continue
        found = _parts_of(token[0])
        if is_after_per:
            measure = found.get("what")
            found = {"per": measure} if measure in _AFTER_PER else {}
        elif only_clear and not _is_clear(token[0], found):
            found = {}
        is_after_per = False
        if not found or not parts.keys().isdisjoint(found):
            holds_unknown = True
            if stops:
                break
            continue
        parts |= found
        end = token.end()
    return end, holds_unknown or is_after_per


def _is_clear(token: str, found: _Parts) -> bool:
    if "scale" in found and "what" not in found:
        return len(token) > 2  # `M` may be a name
    return found.get("what", "€") in _CLEAR


def _parts_of(token: str) -> _Parts:
    """What a word says of a unit; nothing if it is unknown."""
    if token in _SCALES:
        return {"scale": _SCALES[token]}
    known = _WORDS.get(token.lower())
    if known is not None:
        return {known[0]: known[1]}
    if coded := _CODED.fullmatch(token):
        return {"scale": _SCALES[coded[1]], "what": _CODES[coded[2]]}
    if token.strip("'\u2019").startswith("000"):  # `£'000`
        return {"scale": "k"}
    if len(token) > 1 and _is_sign(token[0]):  # `€m`
        scale = {"m": "M", "bn": "billion"}.get(token[1:]) or _SCALES[token[1:]]
        return {"what": token[0], "scale": scale}
    if token and _is_sign(token[-1]):  # `k€`, and `T€`: a scale is never forgotten
        before = token[:-1]
        if before in ("", "US"):
            return {"what": token[-1]}
        return {"what": token[-1], "scale": _SCALES.get(before, before)}
    return {}


# --- the numbers of a passage ---

MONTHS: Final = (
    "janvier january janv jan",
    "février february févr fév feb",
    "mars march mar",
    "avril april avr apr",
    "mai may",
    "juin june jun",
    "juillet july juil jul",
    "août august aug",
    "septembre september sept sep",
    "octobre october oct",
    "novembre november nov",
    "décembre december déc dec",
)
_MONTH: Final = f"(?i:{'|'.join(name for names in MONTHS for name in names.split())})"
_DATE: Final = re.compile(
    r"[0-9]{1,2}([/.-])[0-9]{1,2}\1[0-9]{2,4}(?![0-9])"
    r"|[0-9]{4}([/.-])[0-9]{1,2}\2[0-9]{1,2}(?![0-9])"
    r"|[0-9]{4}-(?:0[1-9]|1[0-2])(?![0-9])"
    r"|[0-9]{1,2} ?[hH:] ?[0-9]{2}(?![0-9])|[0-9]{1,2}[hH](?!\w)"
    rf"|[0-9]{{1,4}} {_MONTH}(?!\w)"
)
_AFTER_MONTH: Final = re.compile(rf"(?<!\w){_MONTH}\.? \Z")
_DIGIT: Final = re.compile("[0-9]")
_NUMBER: Final = re.compile(_DIGITS)
# What makes one word with a number: `A12`, `12e`, `1.2.3`, `12/15`, `1'234`.
_STUCK: Final = re.compile(r"[\w.,'\u2019/:]*")
_NOT_BEFORE: Final = re.compile(r"[\w.,'\u2019/±]")
# A number that goes on: `1.2.3`, `12/15`, `12-B`, `5-` (a minus in accounts), `12 ½`, `3 x 10^6`.
_GOES_ON: Final = re.compile(
    r"[.,'\u2019/:][0-9]|-(?![0-9])| ?[\u00bc-\u00be\u2150-\u215f]| ?[\u00d7x*] ?10(?![0-9])|\^"
)
_BEFORE: Final = re.compile(rf"([^\W\d_]{{0,4}}[{_SIGNS}]|(?<!\w)[A-Z]{{3,4}}) ?\Z")
_RANGE: Final = re.compile(r" ?(?:à|et|ou|to|and|or|-|\u2013) ?")
_PARAGRAPH: Final = re.compile(r"\n[ \t]*\n")
_MANY_DASHES: Final = re.compile(r":?-{3,}:?")

Numbers = Mapping[Decimal, set[Unit]]
# How many times the numbers with these digits may still be read. The digits alone (`_key`) tell
# which ones are worth a full reading: that `12.5` comes with `125` costs only time.
_Left = dict[str, int]


def is_among(number: Number, numbers: Numbers) -> bool:
    """FR-6: the same value, and a unit that does not contradict."""
    if number.value is None:
        return False
    return any(units_agree(number.unit, unit) for unit in numbers.get(number.value, ()))


def numbers_in(text: str, wanted: Collection[Decimal]) -> Numbers:
    """The numbers of a passage that have, but for their sign, one of the `wanted` values: the
    others are not read further. Dates, times and codes are not numbers. In a table, a number
    without unit takes the one of its header, or of the name of its row. A duration may be written
    in letters."""
    text = _DURATION.sub(
        lambda found: _IN_LETTERS[found["count"].lower()] + found["unit"], text.translate(_BLANKS)
    )
    left = {_key(f"{value:f}"): MAX_TIMES for value in wanted}
    numbers: dict[Decimal, set[Unit]] = {}
    at = 0
    for table in read_tables(text) if "|" in text else ():
        _add(numbers, _in_text(text[at : table.start], left))
        _add(numbers, _in_table(table, left))
        at = table.end
    _add(numbers, _in_text(text[at:], left))
    return numbers


def numbers_written(text: str) -> list[Number]:
    """The numbers of a sentence, or of a cell, each once, in their order (spec 034, plan P7): read
    as those of a passage, but for the tables."""
    text = text.translate(_BLANKS)
    every = {_key(found[0]): MAX_TIMES for found in _NUMBER.finditer(text)}
    return list(dict.fromkeys(Number(value, unit) for value, unit in _in_text(text, every)))


def _key(digits: str) -> str:
    return digits.translate(_ONLY_DIGITS).strip("0")


def _add(numbers: dict[Decimal, set[Unit]], found: Iterable[tuple[Decimal, Unit]]) -> None:
    for value, unit in found:
        numbers.setdefault(value, set()).add(unit)


_Found = Iterator[tuple[Decimal, Unit]]


def _in_table(table: Table, left: _Left) -> _Found:
    header = [cell.written for cell in table.header]
    for text in header:
        yield from _in_text(text, left)
    above: list[str] = []
    known: dict[str, Unit] = {}

    def unit_of(text: str) -> Unit:
        if text not in known:
            known[text] = unit_of_header(text)
        return known[text]

    for row in table.rows:
        texts = [cell.written if cell.text is None else cell.text for cell in row]
        if above and _are_dashes(texts):  # another table, stuck to this one
            header = above
        above = texts
        for column, text in enumerate(texts):
            if _DIGIT.search(text) is None:
                if column < len(header) and _is_unit(text):  # a second line of header
                    header[column] = f"({text.strip('()')})"
                continue
            for value, unit in _in_cell(text, left):
                if unit.what is None:
                    if len(texts) > len(header):  # nobody knows which header is above
                        continue
                    name = unit_of(texts[0]) if column > 0 else NO_UNIT
                    given = unit_given(unit_of(header[column]), name)
                    if given is None:
                        continue
                    unit = completed(unit, given)
                yield value, unit


def _are_dashes(texts: list[str]) -> bool:
    return any(texts) and all(not text or _MANY_DASHES.fullmatch(text) for text in texts)


def _is_unit(text: str) -> bool:
    if text.startswith("("):
        return unit_of_header(text) != NO_UNIT
    return bool(_parts_of(text))


def _in_cell(text: str, left: _Left) -> _Found:
    if text[0] in "(-\u2212" and (text[-1] == ")" or text[1:2] == " "):
        return iter(())  # `(1 234)`, `- 5`: maybe a negative number
    return _in_text(text, left)


@dataclass
class _Read:
    """A number of a passage. Its unit is read only if it is asked for."""

    text: str
    start: int
    end: int
    value: Decimal | None  # None: not wanted, or read in two ways

    @cached_property
    def suffix(self) -> tuple[_Parts, int]:
        """The unit written after it, and where it ends."""
        parts: _Parts = {}
        if self.end == len(self.text):
            return parts, self.end
        limit = _PARAGRAPH.search(self.text, self.end, self.end + MAX_LENGTH)
        after = self.text[self.end : limit.start() if limit else self.end + MAX_LENGTH]
        length, _ = _collect(after, 0, parts, stops=True)
        return parts, self.end + length

    def signed(self, before: "_Read | None") -> tuple[str, Unit] | None:
        """Its sign and its unit; None if one of them is doubtful. `before`: the number before."""
        text, start = self.text, self.start
        if start == 0:
            return "", _unit(self.suffix[0])
        # What belongs to the previous number.
        free = before.suffix[1] if before and start - before.end < MAX_LENGTH else 0
        if _AFTER_MONTH.search(text[max(free, start - 12) : start]):
            return None
        currency = _BEFORE.search(text[max(free, start - 6) : start])
        prefix = _parts_of(currency[1]) if currency else {}
        first = start
        if currency and "what" in prefix:
            first = start - len(currency[0])
        else:
            prefix = {}
        signs = {_sign(text, start, free), _sign(text, first, free)}
        suffix, _ = self.suffix
        if None in signs or not prefix.keys().isdisjoint(suffix):
            return None
        return "-" if "-" in signs else "", _unit(prefix | suffix)


def _in_text(text: str, left: _Left) -> _Found:
    before: _Read | None = None
    # A wanted number, while the next one may give it its unit: « entre 10 et 12 M€ ».
    waiting: tuple[Decimal, Unit] | None = None
    at = 0
    while (digit := _DIGIT.search(text, at)) is not None:
        read, at = _read_at(text, digit.start(), left)
        if read is None:
            continue
        found = None
        is_range = (
            waiting is not None
            and before is not None
            and _RANGE.fullmatch(text, before.end, read.start) is not None
        )
        if is_range or read.value is not None:
            found = read.signed(before)
        if waiting is not None:
            yield waiting[0], completed(waiting[1], found[1]) if is_range and found else waiting[1]
        waiting = None
        if found is not None and read.value is not None:
            waiting = (-read.value if found[0] else read.value, found[1])
        before = read
    if waiting is not None:
        yield waiting


def _read_at(text: str, start: int, left: _Left) -> tuple[_Read | None, int]:
    """The number that starts at `start`, if it is one, and where the reading goes on. Its value is
    read only if it is wanted."""
    digits = _NUMBER.match(text, start)
    end = digits.end() if digits else start + 1
    if digits is None or (start > 0 and _NOT_BEFORE.match(text, start - 1)):
        return None, _after_word(text, end)
    if date := _DATE.match(text, start):
        return None, date.end()
    key = _key(digits[0])
    if left.get(key, 0) == 0:
        return _Read(text, start, end, None), end
    if _GOES_ON.match(text, end):
        return None, _after_word(text, end)
    if text[end : end + 1].isalnum():
        following = _TOKEN.match(text, end)
        if following is None or not _parts_of(following[0]):
            return None, _after_word(text, end)
    is_number, value = _value_of(digits[0])
    if not is_number:
        return None, end
    left[key] -= 1
    return _Read(text, start, end, value), end


def _after_word(text: str, end: int) -> int:
    stuck = _STUCK.match(text, end)
    return stuck.end() if stuck else end


def _sign(text: str, at: int, free: int) -> str | None:
    """`-` if a minus is written just before `at`, else nothing; None if nobody can tell."""
    sign, before = text[at - 1 : at], text[max(0, at - 2) : max(0, at - 1)]
    if sign == " " and before == "\u2212":
        return None
    if sign not in ("-", "\u2212", "\u2013") or not sign:
        return ""
    if 0 < at - 1 <= free or before.isdigit():  # `10-12`, `10 €-12 €`
        return ""
    if before in ("", " ", "\t", "\n", "\r", "(", "|"):
        return None if sign == "\u2013" else "-"
    return None


def _is_sign(char: str) -> bool:
    return char in "$£¥€" or "\u20a0" <= char <= "\u20cf"
