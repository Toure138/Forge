"""The exact numbers of the missions, computed again from the files alone (spec 032, FR-4). Nothing
here comes from the tables of `documents.py`: a number that changes in a document makes the
expected result of its mission wrong, and the check says so."""

import csv
import io
import re
from collections.abc import Callable, Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

Texts = Mapping[str, str]  # {file: its text}


def _rows(texts: Texts, file: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(texts[file])))


def _unpaid(texts: Texts) -> list[Decimal]:
    paid = {
        row["Élève"]: Decimal(row["Montant payé en euros"])
        for row in _rows(texts, "paiements-mars-2026.csv")
    }
    classes: dict[str, Decimal] = {}
    for row in _rows(texts, "echeances-mars-2026.csv"):
        left = Decimal(row["Montant dû pour mars en euros"]) - paid.get(row["Élève"], Decimal(0))
        classes[row["Classe"]] = classes.get(row["Classe"], Decimal(0)) + left
    return [*classes.values(), sum(classes.values(), Decimal(0))]


def _overruns(texts: Texts) -> list[Decimal]:
    gaps = [
        Decimal(row["Dépensé en euros"]) - Decimal(row["Prévu en euros"])
        for row in _rows(texts, "budget-premier-semestre-2026.csv")
    ]
    return [*(gap for gap in gaps if gap > 0), sum(gaps, Decimal(0))]


def _contracts(texts: Texts) -> list[Decimal]:
    """From the contracts; the table of the lots must say the same."""
    monthly = [
        Decimal(found[1].replace(" ", ""))
        for name, text in texts.items()
        if name.startswith("contrat-")
        and (found := re.search(r"Le prix est de ([\d ]+) € hors taxes par mois", text))
    ]
    lots = [
        Decimal(row["Montant annuel HT en euros"]) for row in _rows(texts, "marche-lots-2026.csv")
    ]
    if len(monthly) != 8 or 12 * sum(monthly) != sum(lots):
        raise ValueError("the contracts and the table of the lots do not agree")
    return [12 * sum(monthly, Decimal(0))]


def _pupils(texts: Texts) -> list[Decimal]:
    counts = [Decimal(row["Élèves inscrits"]) for row in _rows(texts, "effectifs-2025-2026.csv")]
    mean = sum(counts, Decimal(0)) / len(counts)
    return [
        mean.quantize(Decimal("0.1"), ROUND_HALF_UP),
        30 * len(counts) - sum(counts, Decimal(0)),
    ]


def _trip(texts: Texts) -> list[Decimal]:
    rows = _rows(texts, "frais-voyage-vienne.csv")
    return [sum((Decimal(row["Montant en euros"]) for row in rows), Decimal(0))]


def _months(texts: Texts) -> list[Decimal]:
    return [
        sum((Decimal(n) for n in re.findall(r"\| (\d+) \|", text)), Decimal(0))
        for name, text in texts.items()
        if name.startswith("depenses-")
    ]


# The missions whose numbers come from a calculation.
CALCULATIONS: Final[Mapping[str, Callable[[Texts], list[Decimal]]]] = {
    "M14": _unpaid,
    "M15": _overruns,
    "M16": _contracts,
    "M17": _pupils,
    "M18": _months,
    "R04": _trip,
}
