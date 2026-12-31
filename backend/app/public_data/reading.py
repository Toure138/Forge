"""What the server of data.gouv.fr says, from its text to fields (spec 051, plan P1).

Its tools answer with a text, not with fields. Everything here is untrusted: a title or a
description may hold anything. Identifiers must have their exact shape. What tells where data comes
from (producer, dates, license) is written AFTER the description, so its last occurrence is the
true one. A text that is not understood is an error, never a guess.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

PublicDataErrorKind = Literal["unreachable", "timeout", "not_found", "elsewhere", "too_large"]

DATASET_ID: Final = r"^[0-9a-f]{24}$"
FILE_ID: Final = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
SITE: Final = "https://www.data.gouv.fr/datasets/"

MAX_TITLE: Final = 300
MAX_DESCRIPTION: Final = 600
MAX_FILES: Final = 100
MAX_COLUMNS: Final = 60
MAX_CELL: Final = 200
_UNITS: Final = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}


class PublicDataError(Exception):
    """A closed reason: never an address, a title nor the text of the service."""

    def __init__(self, kind: PublicDataErrorKind) -> None:
        super().__init__(kind)
        self.kind = kind


@dataclass(frozen=True)
class DatasetHit:
    id: str
    title: str
    publisher: str | None


@dataclass(frozen=True)
class Found:
    total: int
    datasets: tuple[DatasetHit, ...]


@dataclass(frozen=True)
class Dataset:
    id: str
    title: str
    publisher: str | None
    description: str
    updated_at: datetime | None
    license: str | None
    address: str | None


@dataclass(frozen=True)
class PublicFile:
    """`size_bytes`: about, the service rounds it. `address` never leaves the server."""

    id: str
    title: str
    format: str | None
    size_bytes: int | None
    address: str | None


@dataclass(frozen=True)
class Preview:
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    total_rows: int | None


def _refuse_errors(text: str) -> None:
    if text.startswith("Error: ") and text.rstrip().endswith("not found."):
        raise PublicDataError("not_found")
    if text.startswith("Error: "):
        raise PublicDataError("unreachable")


def _line(value: str, most: int) -> str:
    return " ".join(value.split())[:most]


def _values(lines: Sequence[str], key: str) -> list[str]:
    start = f"{key}: "
    return [line.strip().removeprefix(start) for line in lines if line.strip().startswith(start)]


def _last(lines: Sequence[str], key: str, most: int = MAX_TITLE) -> str | None:
    values = _values(lines, key)
    return (_line(values[-1], most) or None) if values else None


def _identifier(lines: Sequence[str], key: str, shape: str) -> str | None:
    """The first one: it is written just under the title."""
    values = _values(lines, key)
    return values[0] if values and re.fullmatch(shape.strip("^$"), values[0]) else None


def _entries(text: str) -> list[list[str]]:
    """« 1. title », « 2. title »…: a number out of its turn belongs to the entry before it."""
    entries: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith(f"{len(entries) + 1}. "):
            entries.append([line.split(". ", 1)[1]])
        elif entries:
            entries[-1].append(line)
    return entries


def _number(pattern: str, text: str) -> int | None:
    match = re.search(pattern, text, re.MULTILINE)
    return None if match is None else int(match.group(1))


def searched(text: str) -> Found:
    _refuse_errors(text)
    if text.startswith("No datasets found"):
        return Found(0, ())
    total = _number(r"\AFound (\d{1,9}) dataset", text)
    if total is None:
        raise PublicDataError("unreachable")
    return Found(
        total,
        tuple(
            DatasetHit(found, _line(entry[0], MAX_TITLE), _last(entry[1:], "Organization"))
            for entry in _entries(text)
            if (found := _identifier(entry[1:], "ID", DATASET_ID)) is not None
        ),
    )


def _moment(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def dataset(text: str) -> Dataset:
    _refuse_errors(text)
    lines = text.splitlines()
    start = "Dataset Information: "
    found = _identifier(lines, "ID", DATASET_ID)
    if not lines or not lines[0].startswith(start) or found is None:
        raise PublicDataError("unreachable")
    addresses = [a for a in _values(lines, "URL") if re.fullmatch(rf"{SITE}[\w%.-]+/?", a)]
    description = re.search(
        r"^(?:Full )?[Dd]escription: (.*?)(?=^\w[\w ]*: |\Z)", text, re.MULTILINE | re.DOTALL
    )
    return Dataset(
        id=found,
        title=_line(lines[0].removeprefix(start), MAX_TITLE),
        publisher=_last(lines, "Organization"),
        description=_line(description.group(1), MAX_DESCRIPTION) if description else "",
        updated_at=_moment(_last(lines, "Last updated")),
        license=_last(lines, "License"),
        address=addresses[0] if addresses else None,
    )


def _size(value: str | None) -> int | None:
    match = re.fullmatch(r"(\d{1,9}(?:\.\d)?) (B|KB|MB|GB)", value or "")
    return None if match is None else round(float(match.group(1)) * _UNITS[match.group(2)])


def files(text: str) -> tuple[PublicFile, ...]:
    _refuse_errors(text)
    if not text.startswith("Resources in dataset: "):
        raise PublicDataError("unreachable")
    return tuple(
        PublicFile(
            id=found,
            title=_line(entry[0], MAX_TITLE),
            format=_last(entry[1:], "Format", 20),
            size_bytes=_size(_last(entry[1:], "Size")),
            address=_last(entry[1:], "URL", 2048),
        )
        for entry in _entries(text)[:MAX_FILES]
        if (found := _identifier(entry[1:], "Resource ID", FILE_ID)) is not None
    )


def preview(text: str) -> Preview | None:
    """None: the service has no table for this file, which may still be taken."""
    _refuse_errors(text)
    if not text.startswith("Querying resource: "):
        raise PublicDataError("unreachable")
    head, found, data = text.partition("\nData (")
    columns = _values(head.splitlines(), "Columns")
    if not found or not columns:
        return None
    # Split on the names used by the first row: a name of a column may hold « , ».
    blocks = re.split(r"^  Row \d+:$", data, flags=re.MULTILINE)[1:]
    names: list[str] = []
    rest = columns[-1]
    first = re.findall(r"^    (.*)$", blocks[0], re.MULTILINE) if blocks else []
    for line in first:
        name = next((rest[:i] for i in _ends(rest) if line.startswith(f"{rest[:i]}: ")), None)
        if name is not None:
            names.append(name)
            rest = rest[len(name) + 2 :]
    if rest or not names:
        return None
    rows = []
    for block in blocks:
        cells = {name: "" for name in names}
        waiting = iter(names)
        name = next(waiting, None)
        for line in block.splitlines():
            if name is not None and line.startswith(f"    {name}: "):
                cells[name] = _line(line[len(name) + 5 :], MAX_CELL)
                name = next(waiting, None)
        rows.append(cells)
    shown = [name for name in names if name != "__id"][:MAX_COLUMNS]
    return Preview(
        columns=tuple(_line(name, MAX_CELL) for name in shown),
        rows=tuple(tuple(cells[name] for name in shown) for cells in rows),
        total_rows=_number(r"^Total rows \(Tabular API\): (\d{1,12})$", head),
    )


def _ends(names: str) -> list[int]:
    """Where the first name of « a, b, c » may end, the longest first."""
    return [len(names), *sorted((m.start() for m in re.finditer(", ", names)), reverse=True)]
