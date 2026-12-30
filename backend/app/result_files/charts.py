"""The drawings of a file (spec 036, plan P5; FR-2, FR-7): only the numbers that Forge found in
their sources (spec 027, 035), as `AnswerBlock` says them.

Bars are simple shapes, made by each writer. A curve is a picture that holds nothing but figures.
Every word stays a real text of the file, beside the drawing.
"""

import io
import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final, Literal

from PIL import Image, ImageDraw, ImageFont

from app.result_files.content import Run, TableBlock, plain, seen
from app.schemas.answer_blocks import AnswerBlock, Chart

# In the order of the columns, those of the screen (`index.css`, `signs.ts`).
COLOURS: Final = ("1A4F9C", "C96400", "009E86", "B0307A")
SIGNS: Final = ("●", "■", "▲", "◆")
CURVE_SIZE: Final = (1600, 720)  # pixels
_SHARPER: Final = 2  # drawn larger, then reduced
_TICKS: Final = 5

Kind = Literal["bars", "curve"]


@dataclass(frozen=True)
class Series:
    name: str
    values: dict[int, tuple[str, Decimal]]  # by row: as written, and its value


@dataclass(frozen=True)
class Drawing:
    """`rows`: those drawn, each with its name; `days`: of a curve."""

    kind: Kind
    label: str
    series: tuple[Series, ...]
    rows: tuple[tuple[int, str], ...]
    days: dict[int, date]

    @property
    def named(self) -> bool:
        """Whether each value says its series."""
        return len(self.series) > 1

    @property
    def span(self) -> tuple[float, float]:
        """What the bars go from and to: the zero is always in it."""
        values = [float(value) for one in self.series for _, value in one.values.values()]
        return min(0.0, *values), max(0.0, *values)


def drawings_of(
    table: TableBlock, place: int, blocks: Sequence[AnswerBlock]
) -> tuple[Drawing, ...]:
    """Those of a table, the `place`th of the text from 1: none unless its block says the same
    size."""
    block = next((block for block in blocks if block.line == table.line), None)
    if block is None or (block.rows, block.columns) != (len(table.rows), len(table.header)):
        return ()
    return tuple(
        drawing for chart in block.charts if (drawing := _drawing(table, place, block, chart))
    )


def _drawing(table: TableBlock, place: int, block: AnswerBlock, chart: Chart) -> Drawing | None:
    kind: Kind | None = next((view for view in chart.views if view != "indicators"), None)
    if kind is None:
        return None
    rows = [row for row in range(block.rows) if row not in block.left_out]
    series = tuple(
        Series(
            _name(table.header[column.column]),
            {
                cell.row: (seen(cell.text), Decimal(cell.value))
                for cell in column.cells
                if cell.text is not None and cell.value is not None
            },
        )
        for column in chart.columns
    )
    return Drawing(
        kind,
        f"Tableau {place} en {'barres' if kind == 'bars' else 'courbe'}",
        series,
        tuple((row, _name(table.rows[row][0]) if table.rows[row] else "") for row in rows),
        {day.row: day.day for day in block.days or []} if kind == "curve" else {},
    )


def _name(cell: Sequence[Run]) -> str:
    return " ".join(plain(cell, sources=False).split())


def curve_picture(drawing: Drawing) -> bytes:
    """A PNG: the dates at their true distance, a value every few lines, and a sign of its own for
    each series."""
    width, height = (side * _SHARPER for side in CURVE_SIZE)
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(28 * _SHARPER)
    values = [float(value) for one in drawing.series for _, value in one.values.values()]
    ticks = _ticks(min(values), max(values))
    labels = [_figures(tick, ticks) for tick in ticks]
    left = int(max(draw.textlength(label, font) for label in labels)) + 36 * _SHARPER
    right, top, bottom = width - 90 * _SHARPER, 30 * _SHARPER, height - 80 * _SHARPER
    days = sorted(set(drawing.days.values()))
    first, last = days[0].toordinal(), days[-1].toordinal()

    def x(day: date) -> float:
        if first == last:
            return (left + right) / 2
        return left + (day.toordinal() - first) / (last - first) * (right - left)

    def y(value: float) -> float:
        return bottom - (value - ticks[0]) / (ticks[-1] - ticks[0]) * (bottom - top)

    for tick, label in zip(ticks, labels, strict=True):
        at = y(tick)
        draw.line([(left, at), (right, at)], fill="#D5D5D5", width=2 * _SHARPER)
        draw.text((left - 18 * _SHARPER, at), label, fill="#444444", font=font, anchor="rm")
    for day, label in _dates(days, x, draw, font):
        draw.text((x(day), bottom + 22 * _SHARPER), label, fill="#444444", font=font, anchor="mt")
    for place, one in enumerate(drawing.series):
        colour = f"#{COLOURS[place % len(COLOURS)]}"
        points = sorted(
            (x(drawing.days[row]), y(float(value))) for row, (_, value) in one.values.items()
        )
        if len(points) > 1:
            draw.line(points, fill=colour, width=5 * _SHARPER, joint="curve")
        for point in points:
            _sign(draw, place, point, colour)
    out = io.BytesIO()
    image.resize(CURVE_SIZE, Image.Resampling.LANCZOS).save(out, "PNG", optimize=True)
    return out.getvalue()


def _ticks(least: float, greatest: float) -> list[float]:
    """Round values around all of them; from the zero unless that would crush their changes
    (`scale.ts`)."""
    if least > 0 and least <= greatest / 2:
        least = 0
    elif greatest < 0 and greatest >= least / 2:
        greatest = 0
    if least == greatest:
        least, greatest = least - (abs(least) or 1) / 2, greatest + (abs(greatest) or 1) / 2
    rough = (greatest - least) / _TICKS
    power = 10.0 ** math.floor(math.log10(rough))
    step = next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= rough * 0.999)
    start, end = math.floor(least / step), math.ceil(greatest / step)
    return [n * step for n in range(start, end + 1)]


def _figures(tick: float, ticks: Sequence[float]) -> str:
    step = ticks[1] - ticks[0]
    decimals = max(0, -math.floor(math.log10(step) + 1e-9))
    if round(step, decimals) != step:  # 2,5
        decimals += 1
    written = f"{tick:,.{min(decimals, 6)}f}"
    return written.replace(",", " ").replace(".", ",").replace("-0", "0", 1 if tick == 0 else 0)


def _dates(
    days: Sequence[date],
    x: Callable[[date], float],
    draw: ImageDraw.ImageDraw,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> Iterator[tuple[date, str]]:
    """As many as there is room for, the first and the last ones included."""
    shape = "%m/%Y" if all(day.day == days[0].day for day in days) else "%d/%m/%Y"
    room = draw.textlength("00/00/0000", font) * 1.25
    end, last = float("-inf"), x(days[-1])
    for day in days:
        at = x(day)
        if day is days[-1] or (at - end >= room and last - at >= room):
            end = at
            yield day, day.strftime(shape)


def _sign(draw: ImageDraw.ImageDraw, place: int, point: tuple[float, float], colour: str) -> None:
    (x, y), r = point, 11 * _SHARPER
    match place % len(SIGNS):
        case 0:
            draw.ellipse((x - r, y - r, x + r, y + r), fill=colour)
        case 1:
            draw.rectangle((x - r, y - r, x + r, y + r), fill=colour)
        case 2:
            draw.polygon(
                [(x, y - r * 1.2), (x + r * 1.2, y + r), (x - r * 1.2, y + r)], fill=colour
            )
        case _:
            draw.polygon(
                [(x, y - r * 1.4), (x + r * 1.4, y), (x, y + r * 1.4), (x - r * 1.4, y)],
                fill=colour,
            )
