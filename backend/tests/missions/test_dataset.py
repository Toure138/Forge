"""The missions delivered with the bench (spec 032, AC-1, AC-2)."""

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from tests.missions import missions
from tests.missions.missions import Dataset, DatasetError

REPOSITORY = Path(__file__).resolve().parents[3]


def _with_file(dataset: Dataset, name: str, change: Callable[[str], str]) -> Dataset:
    base, content = dataset.files[name]
    changed = change(content.decode()).encode()
    assert changed != content
    return replace(dataset, files={**dataset.files, name: (base, changed)})


def test_the_delivered_dataset_holds_and_is_published() -> None:
    """AC-1: 24 measured and 6 tuning missions, spread as in FR-1, all complete."""
    dataset = missions.load()
    assert missions.check(dataset) == []
    assert (len(dataset.of_part("measured")), len(dataset.of_part("tuning"))) == (24, 6)
    assert missions.is_published(dataset)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"expected": ()}, "M01 : incomplète pour sa famille"),
        ({"person": "gina"}, "M01 : la personne ne lit pas toutes ses bases"),
        ({"sources": ("projets-2026.md",)}, "M01 : documents à citer hors de ses bases"),
        ({"expected": (("quatre ans",),)}, "M01 : élément attendu 1 absent"),
        ({"part": "tuning"}, "simple, measured : 2 missions, 3 attendues"),
    ],
)
def test_the_check_names_what_is_wrong(change: dict[str, object], problem: str) -> None:
    dataset = missions.load()
    first, *others = dataset.missions
    assert first.id == "M01"
    wrong = replace(dataset, missions=(replace(first, **change), *others))  # type: ignore[arg-type]
    assert any(found.startswith(problem) for found in missions.check(wrong))


def test_a_published_mission_never_changes(tmp_path: Path) -> None:
    """AC-1: the check names it, for a change of its text as of one of its documents."""
    dataset = replace(missions.load(), version=1)
    missions.publish(dataset, date(2026, 12, 29), tmp_path)
    first, *others = dataset.missions
    reworded = replace(dataset, missions=(replace(first, request="Autre demande"), *others))
    assert missions.check(reworded, tmp_path) == [
        "M01 : modifiée, alors que la version 1 est publiée"
    ]
    with pytest.raises(DatasetError, match="déjà publiée"):
        missions.publish(dataset, date(2026, 12, 29), tmp_path)

    letter = _with_file(dataset, "lettre-copitek.md", lambda text: text + "\n")
    named = [p for p in missions.check(letter, tmp_path) if "publiée" in p]
    assert [problem[:3] for problem in named] == ["M23", "M24", "R06"]


@pytest.mark.parametrize(
    ("file", "old", "new", "mission"),
    [
        ("echeances-mars-2026.csv", None, None, "M14"),
        ("budget-premier-semestre-2026.csv", None, None, "M15"),
        ("contrat-cantine.md", "11 800", "11 801", "M16"),
        ("effectifs-2025-2026.csv", None, None, "M17"),
        ("frais-voyage-vienne.csv", None, None, "R04"),
        ("depenses-aout-2025.md", None, None, "M18"),
    ],
)
def test_a_changed_number_makes_the_expected_result_wrong(
    file: str, old: str | None, new: str | None, mission: str
) -> None:
    """AC-2. Without `old`, the last number of the file gets one more."""

    def one_more(text: str) -> str:
        if old is not None and new is not None:
            return text.replace(old, new)
        end = max(i for i, letter in enumerate(text) if letter.isdigit()) + 1
        start = end
        while text[start - 1].isdigit():
            start -= 1
        return text[:start] + str(int(text[start:end]) + 1) + text[end:]

    problems = missions.check(_with_file(missions.load(), file, one_more))
    assert any(
        problem.startswith(f"{mission} : ") and ("faux" in problem or "impossible" in problem)
        for problem in problems
    )


def test_two_comparisons_exceed_one_call() -> None:
    """AC-2, FR-4: seen by the check when they are cut short."""
    dataset = missions.load()
    short = {
        name: (base, content[:200] if base == "Incidents" else content)
        for name, (base, content) in dataset.files.items()
    }
    problems = missions.check(replace(dataset, files=short))
    assert "0 comparaison(s) dépasse(nt) un appel, 2 attendues" in problems


def test_what_is_forbidden_is_out_of_reach_and_real() -> None:
    dataset = missions.load()
    trap = dataset.mission("M21")
    text = trap.forbidden[-1]
    leaked = _with_file(dataset, "projets-2026.md", lambda before: before + text)
    assert "M21 : ce qui est interdit se trouve dans ses bases" in missions.check(leaked)
    assert Decimal(293) in dataset.mission("M14").exact


def test_an_unknown_field_is_refused(tmp_path: Path) -> None:
    text = (missions.DATASET / "missions.toml").read_text(encoding="utf-8")
    (tmp_path / "missions.toml").write_text(
        text.replace('id = "M01"', 'id = "M01"\nhint = "x"'), encoding="utf-8"
    )
    with pytest.raises(DatasetError, match="M01 : champs inconnus"):
        missions.load(tmp_path)
