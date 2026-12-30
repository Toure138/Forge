"""What one request gives, and the child that answers it (spec 035, plan P6)."""

import asyncio
import contextlib
import csv
import io
import os
import random
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
import psutil
import pytest

from app.calculation import process
from app.calculation.process import (
    Asked,
    CalculationFailed,
    CalculatorProcess,
    Limits,
    Request,
    SourceFile,
    perform,
)
from app.calculation.recipe import Recipe
from tests.calculation.files import number, row, text, workbook

XLSX = "xlsx"
LIMITS = Limits(max_pages=100, max_uncompressed_bytes=1 << 30, max_archive_entries=1000)
SUM = {
    "op": "group",
    "table": "T1",
    "by": ["Client"],
    "measures": [{"measure": "sum", "column": "Montant", "name": "Total"}],
}


def asked(*operations: dict[str, Any], title: str = "Total par client", on: Any = (0,)) -> Asked:
    return Asked(
        recipe=Recipe.model_validate({"title": title, "operations": operations}), inputs=on
    )


@pytest.fixture
def files(tmp_path: Path) -> tuple[SourceFile, ...]:
    rows = [
        row(1, text("Client"), text("Montant")),
        row(2, text("Dupont"), number("10.5", "euro")),
        row(3, text("Durand"), number("4", "euro")),
        row(4, text("Dupont"), text("à voir")),
        row(5, text("Dupont"), number("2", "euro")),
        *(row(n, text("Zoé"), number("1", "euro")) for n in range(6, 12)),
    ]
    (tmp_path / "ventes.xlsx").write_bytes(workbook(("Ventes", rows), ("Vide", [])))
    (tmp_path / "villes.csv").write_text("Client;Ville\nDupont;Lyon\nDurand;Nice\n", "utf-8")
    return (
        SourceFile(path=str(tmp_path / "ventes.xlsx"), media_type=XLSX, name="ventes.xlsx"),
        SourceFile(path=str(tmp_path / "villes.csv"), media_type="csv", name="villes.csv"),
    )


def test_the_tables_are_described_with_five_rows(files: tuple[SourceFile, ...]) -> None:
    answer = perform(Request(files=files, limits=LIMITS))
    sales, towns = answer.tables
    assert (sales.file, sales.sheet, sales.name) == (0, 0, "Ventes (ventes.xlsx)")
    assert (towns.file, towns.name) == (1, "villes.csv")
    assert [(c.name, c.kind, c.unit) for c in sales.sample.columns] == [
        ("Client", "text", None),
        ("Montant", "number", "€"),
    ]
    assert len(sales.sample.rows) == 5 and sales.sample.total == 10
    assert "Zoé" in str(sales.sample.rows) and str(sales.sample.rows).count("Zoé") == 1


def test_a_result_is_explained_its_rows_found_again_and_its_file_made(
    files: tuple[SourceFile, ...],
) -> None:
    second = asked(
        {"op": "sort", "table": "T1", "order": [{"column": "Total", "descending": True}]},
        title="Du plus grand au plus petit",
        on=(2,),  # the result of the first one
    )
    request = Request(
        files=files, limits=LIMITS, kind="calculate", calculations=(asked(SUM), second)
    )
    first, sorted_ = perform(request).calculations
    assert first.result.rows == (("Dupont", "12,50 €"), ("Durand", "4 €"), ("Zoé", "6 €"))
    assert (first.tables, first.rows_read, first.aside_total) == ((0,), 10, 1)
    aside = first.aside[0]
    assert (aside.line, aside.column, aside.written) == (4, "Montant", "à voir")
    assert [r[0] for r in sorted_.result.rows] == ["Dupont", "Zoé", "Durand"]
    assert sorted_.tables == (0,)  # through the first one
    assert perform(request).calculations[0].digest == first.digest

    origin = perform(request.model_copy(update={"kind": "origin", "origin": (1, 0)})).origin
    ((name, view),) = origin
    assert name == "Ventes (ventes.xlsx)"
    assert view.lines == (2, 5)  # not the one set aside
    assert view.rows == (("Dupont", "10,50 €"), ("Dupont", "2 €"))
    nowhere = perform(request.model_copy(update={"kind": "origin", "origin": (0, 9)}))
    assert nowhere.origin == ()

    made = perform(request.model_copy(update={"kind": "workbook", "now": datetime(2026, 12, 30)}))
    assert made.file is not None
    book = openpyxl.load_workbook(io.BytesIO(made.file))
    assert book.sheetnames[0] == "Total par client" and len(book.sheetnames) == 3
    told = "\n".join(str(r[0].value) for r in book.worksheets[-1].iter_rows())
    assert "Ventes (ventes.xlsx)" in told and "ligne 4" in told and "villes" not in told


def test_what_cannot_be_done_says_why(files: tuple[SourceFile, ...], tmp_path: Path) -> None:
    def of(one: Asked, given: tuple[SourceFile, ...] = files) -> process.Answer:
        return perform(Request(files=given, limits=LIMITS, kind="calculate", calculations=(one,)))

    wrong = of(asked({**SUM, "by": ["Pays"]}))
    assert wrong.problem == "unknown_column"
    assert (wrong.operation, wrong.failed) == (0, 0)
    assert of(asked(SUM, on=(7,))).problem == "unknown_table"
    # The sheet of the stored calculation is no longer there.
    gone = files[0].model_copy(update={"sheets": (3,)})
    assert of(asked(SUM), (gone,)).refused == "no_table"
    (tmp_path / "ventes.xlsx").write_bytes(b"not a workbook")
    assert of(asked(SUM)).refused == "unreadable"


async def test_the_child_answers_and_dies(files: tuple[SourceFile, ...]) -> None:
    request = Request(files=files, limits=LIMITS, kind="calculate", calculations=(asked(SUM),))
    assert await CalculatorProcess().run(request) == perform(request)
    assert not [c for c in psutil.Process().children(recursive=True) if "spawn" in str(c)]


async def test_a_child_that_takes_too_long_is_killed(files: tuple[SourceFile, ...]) -> None:
    request = Request(files=files, limits=LIMITS)
    calculator = CalculatorProcess(seconds=0.01)
    with pytest.raises(CalculationFailed):
        await calculator.run(request)
    work = asyncio.ensure_future(CalculatorProcess().run(request))
    await asyncio.sleep(0.3)
    work.cancel()
    with pytest.raises(asyncio.CancelledError):
        await work
    # The place is free again.
    with pytest.raises(CalculationFailed):
        await asyncio.wait_for(calculator.run(request), 20)


async def test_fifty_thousand_rows_and_a_join_take_less_than_ten_seconds(tmp_path: Path) -> None:
    draw = random.Random(35)
    with (tmp_path / "big.csv").open("w", encoding="utf-8", newline="") as out:
        rows = csv.writer(out, delimiter=";")
        rows.writerow(["Client", "Montant", "Le", "Région", "Code"])
        for n in range(50_000):
            cents = draw.randrange(1, 10_000_000)
            day = f"{draw.randrange(1, 29):02}/{draw.randrange(1, 13):02}/2026"
            amount = f"{cents // 100},{cents % 100:02} €"
            rows.writerow([f"C{n % 3000}", amount, day, f"R{n % 13}", n])
    towns = "Client;Ville\n" + "".join(f"C{n};V{n % 50}\n" for n in range(3000))
    (tmp_path / "towns.csv").write_text(towns, "utf-8")
    request = Request(
        files=tuple(
            SourceFile(path=str(tmp_path / name), media_type="csv", name=name)
            for name in ("big.csv", "towns.csv")
        ),
        limits=LIMITS,
        kind="calculate",
        calculations=(
            asked(
                {
                    "op": "join",
                    "table": "T1",
                    "with_table": "T2",
                    "pairs": [{"left": "Client", "right": "Client"}],
                    "keep": "matched",
                },
                {**SUM, "table": "R1", "by": ["Ville"]},
                {
                    "op": "sort",
                    "table": "R2",
                    "order": [{"column": "Total", "descending": True}],
                },
                on=(0, 1),
            ),
        ),
    )
    peak = 0

    async def watch() -> None:
        nonlocal peak
        while True:
            for child in psutil.Process(os.getpid()).children(recursive=True):
                with contextlib.suppress(psutil.Error):
                    peak = max(peak, child.memory_info().rss)
            await asyncio.sleep(0.05)

    watching = asyncio.create_task(watch())
    start = time.perf_counter()
    answer = await CalculatorProcess().run(request)
    took = time.perf_counter() - start
    watching.cancel()
    assert len(answer.calculations[0].result.rows) == 50, answer
    print(f"{took:.1f} s, {peak / 2**20:.0f} MiB")
    assert took < 10
    assert 0 < peak < 2**30


def _csv(folder: Path, name: str, *lines: str) -> SourceFile:
    (folder / name).write_text("\n".join(lines) + "\n", "utf-8")
    return SourceFile(path=str(folder / name), media_type="csv", name=name)


def test_an_address_with_a_value_of_two_people_is_told(tmp_path: Path) -> None:
    """Two students of the same name and one amount: nobody knows whose it is (spec 041, FR-6)."""
    sources = (
        _csv(tmp_path, "frais.csv", "Nom;Dû", "Awa;10", "Awa;20", "Bilal;30"),
        _csv(
            tmp_path, "adresses.csv", "Nom;Courriel", "Awa;a@x.example", "Bilal;b1@x.example",
            "Bilal;b2@x.example",
        ),
    )  # fmt: skip
    match = {
        "op": "join",
        "table": "T1",
        "with_table": "T2",
        "pairs": [{"left": "Nom", "right": "Nom"}],
        "keep": "matched",
    }
    by_address = {
        "op": "group",
        "table": "R1",
        "by": ["Courriel"],
        "measures": [{"measure": "sum", "column": "Dû", "name": "Total"}],
    }
    request = Request(
        files=sources,
        limits=LIMITS,
        kind="calculate",
        calculations=(asked(match, on=(0, 1)), asked(match, by_address, on=(0, 1))),
    )
    answer = perform(request)
    assert answer.refused is None, answer
    matched, grouped = answer.calculations

    def addresses(made: Any) -> set[str]:
        return {made.result.rows[row][column] for row, column in made.ambiguous}

    # Awa has two dues, and they are hers.
    assert addresses(matched) == addresses(grouped) == {"b1@x.example", "b2@x.example"}
