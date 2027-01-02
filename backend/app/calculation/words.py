"""A calculation in plain French words, for the screen and for the workbook (spec 035, FR-10).

Written by rules from the checked steps and what they did, never by a model. A name of a column or
of a table is untrusted: it is only ever shown as text.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Final

from app.agents.rag.numbers import MONTHS
from app.calculation.engine import StepReport
from app.calculation.recipe import (
    AddStep,
    Arithmetic,
    CompareStep,
    DedupeStep,
    FilterStep,
    GroupStep,
    JoinStep,
    Keep,
    Measured,
    SelectStep,
    SortStep,
    Step,
    Test,
    Value,
)
from app.calculation.sheet_reader import Sheet
from app.calculation.values import Column, Reason, written

REASONS: Final[dict[Reason, str]] = {
    "two_readings": "peut se lire de deux façons",
    "not_a_number": "n'est pas un nombre",
    "not_a_date": "n'est pas une date",
    "no_unit": "n'a pas d'unité, alors que la colonne en a plusieurs",
    "no_result": "formule sans résultat enregistré",
    "excel_error": "erreur dans le fichier",
    "total_row": "ligne de total du fichier, à ne pas compter deux fois",
    "not_computable": "non calculable",
}
_TESTS: Final[dict[Test, str]] = {
    "equal": "=",
    "not_equal": "≠",
    "greater": ">",
    "at_least": "≥",
    "less": "<",
    "at_most": "≤",
    "contains": "contient",
    "starts_with": "commence par",
    "empty": "est vide",
    "not_empty": "n'est pas vide",
    "month": "a pour mois",
    "year": "a pour année",
}
_KEEPS: Final[dict[Keep, str]] = {
    "matched": "les lignes qui ont une paire",
    "all_left": "toutes les lignes, même sans paire",
    "unmatched": "seulement les lignes sans paire",
}
_MEASURES: Final[dict[Measured, str]] = {
    "count": "nombre",
    "sum": "somme",
    "average": "moyenne",
    "min": "plus petite valeur",
    "max": "plus grande valeur",
}
_SIGNS: Final[dict[Arithmetic, str]] = {
    "add": "+",
    "subtract": "\u2212",
    "multiply": "\u00d7",
    "divide": "÷",
}


def quoted(name: str) -> str:
    return f"« {name} »"


def sentences(steps: Sequence[Step], tables: Sequence[tuple[str, Sequence[Column]]]) -> list[str]:
    """One sentence for each step. `tables`: the names and the columns of those given."""
    names = [quoted(name) for name, _ in tables]
    columns: list[Sequence[Column]] = [given for _, given in tables]
    said = []
    for place, step in enumerate(steps):
        text = _sentence(step, columns[step.source], columns, names)
        # What it works on is told when it is not the result just before.
        follows = place > 0 and step.source == len(tables) + place - 1
        said.append(text if follows else f"Dans {names[step.source]} : {text[0].lower()}{text[1:]}")
        names.append(f"le résultat de l'étape {place + 1}")
        columns.append(step.columns)
    return said


def _sentence(
    step: Step, given: Sequence[Column], known: Sequence[Sequence[Column]], names: Sequence[str]
) -> str:
    def name(place: int) -> str:
        return quoted(given[place].name)

    def those(places: Sequence[int]) -> str:
        return ", ".join(map(name, places))

    added = [column.name for column in step.columns[len(given) :]]
    match step.work:
        case FilterStep(conditions):
            asked = [_condition(given[p], test, values) for p, test, values in conditions]
            return f"Garder les lignes où {' et '.join(asked)}."
        case SelectStep(places):
            shown = [
                name(place)
                if given[place].name == column.name
                else f"{name(place)} (renommée {quoted(column.name)})"
                for place, column in zip(places, step.columns, strict=True)
            ]
            return f"Garder les colonnes {', '.join(shown)}."
        case SortStep(order, first):
            by = ", ".join(
                f"{name(p)} {'décroissant' if descending else 'croissant'}"
                for p, descending in order
            )
            only = "" if first is None else f", puis garder les {first} premières lignes"
            return f"Trier par {by}{only}."
        case JoinStep(other, pairs, _, keep, _):
            theirs = known[other]
            on = " et ".join(f"{name(a)} = {quoted(theirs[b].name)}" for a, b in pairs)
            return f"Rapprocher de {names[other]} par {on}, en gardant {_KEEPS[keep]}."
        case GroupStep(by_places, measures):
            shown = [
                f"{quoted(column.name)} : {_measure(kind, place, given)}"
                for column, (kind, place) in zip(
                    step.columns[len(by_places) :], measures, strict=True
                )
            ]
            start = f"Regrouper par {those(by_places)}" if by_places else "Faire le total"
            return f"{start} ({' ; '.join(shown)})."
        case AddStep(calculation, column, by, as_zero, _):
            zero = " Un vide compte pour 0." if as_zero else ""
            new = quoted(added[0])
            if calculation in ("month", "year"):
                part = "le mois" if calculation == "month" else "l'année"
                return f"Ajouter {new} : {part} de {name(column)}."
            second = name(by) if isinstance(by, int) else written(by)
            if calculation == "days_between":
                return f"Ajouter {new} : jours de {second} à {name(column)}."
            return f"Ajouter {new} : {name(column)} {_SIGNS[calculation]} {second}.{zero}"
        case CompareStep(column, reference, as_zero):
            zero = " Un vide compte pour 0." if as_zero else ""
            two = f"{name(column)} à {name(reference)}"
            return f"Comparer {two} : écart ({quoted(added[0])}) et pourcentage.{zero}"
        case DedupeStep(places):
            return f"Enlever les doublons : même {those(places)}."


def _condition(column: Column, test: Test, values: Sequence[Value]) -> str:
    start = f"{quoted(column.name)} {_TESTS[test]}"
    if test == "month":
        return f"{start} {MONTHS[int(str(values[0])) - 1].split()[0]}"
    shown = [_value(value, column.unit) for value in values]
    return start if not shown else f"{start} {' ou '.join(shown)}"


def _value(value: Value, unit: str | None) -> str:
    if isinstance(value, (Decimal, datetime)):
        return written(value, unit if isinstance(value, Decimal) else None)
    return str(value) if isinstance(value, int) else quoted(value)


def _measure(kind: Measured, place: int | None, given: Sequence[Column]) -> str:
    if place is None:
        return "nombre de lignes"
    return f"{_MEASURES[kind]} de {quoted(given[place].name)}"


def notes(report: StepReport) -> list[str]:
    """What an operation left out, what could inflate a total, and the total of all the groups."""
    told = [
        (report.aside, "ligne écartée", "lignes écartées"),
        (report.empty, "valeur vide, non comptée", "valeurs vides, non comptées"),
        (report.removed, "ligne enlevée", "lignes enlevées"),
        (report.unmatched_left, "ligne sans paire", "lignes sans paire"),
        (
            report.unmatched_right,
            "ligne de l'autre tableau sans paire",
            "lignes de l'autre tableau sans paire",
        ),
        (
            report.several_left,
            "ligne a plusieurs paires : elle est répétée",
            "lignes ont plusieurs paires : elles sont répétées",
        ),
        (
            report.several_right,
            "ligne de l'autre tableau sert plusieurs fois",
            "lignes de l'autre tableau servent plusieurs fois",
        ),
    ]
    return [
        *(f"{written(Decimal(n))} {one if n == 1 else many}" for n, one, many in told if n),
        *(
            f"total général de {quoted(column.name)} : {written(total, column.unit)}"
            for column, total in report.totals
        ),
    ]


def about(sheet: Sheet) -> list[str]:
    """What must be known of a table before trusting it."""
    told = []
    if not sheet.titled:
        told.append("Aucun titre de colonne reconnu.")
    if sheet.above:
        told.append(_count(sheet.above, "ligne au-dessus des titres, non lue", "non lues"))
    if sheet.hidden:
        told.append("La feuille est masquée dans le fichier.")
    if sheet.hidden_rows:
        told.append(_count(sheet.hidden_rows, "ligne masquée, comptée", "comptées"))
    if sheet.hidden_columns:
        names = ", ".join(map(quoted, sheet.hidden_columns))
        told.append(f"Colonnes masquées, lues : {names}.")
    if sheet.merged:
        told.append("Des cellules fusionnées : seule la première porte la valeur.")
    return told


def _count(n: int, one: str, many: str) -> str:
    if n == 1:
        return f"1 {one}."
    noun, _, _ = one.rpartition(", ")
    plural = " ".join(f"{word}s" if word in ("ligne", "masquée") else word for word in noun.split())
    return f"{n} {plural}, {many}."


def rounding(columns: Sequence[Column]) -> str | None:
    """The rule of the rounding, when something was rounded."""
    shown = [
        f"{quoted(column.name)} à {column.rounded} décimales"
        for column in columns
        if column.rounded is not None
    ]
    if not shown:
        return None
    return (
        f"Arrondi une seule fois, à la fin : {', '.join(shown)}, au plus proche "
        "(5 s'arrondit vers le haut)."
    )
