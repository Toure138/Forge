"""The missions of the bench: loading, check, published versions (spec 032, FR-1 to FR-5; plan P1).

`load` reads `missions.toml` strictly (an unknown field is a problem). `check` returns every
problem in words, the empty list when all holds: the 24 and 6 missions of FR-1, each complete, the
documents exactly those of `documents.py`, the expected elements really in them, the numbers
computed again, two comparisons too large for one call, what is forbidden nowhere within reach.
A published version (`versions.toml`) never changes: each mission has a fingerprint, its documents
included.
"""

import hashlib
import json
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Final, Literal, get_args

from app.agents.blocks.limits import MAX_INPUT_BYTES
from tests.evaluations.matching import Detector, Language
from tests.missions import documents
from tests.missions.calculations import CALCULATIONS
from tests.missions.grading import Element, numbers_in, present

DATASET: Final = Path(__file__).parent / "dataset"

Family = Literal["simple", "comparison", "chain", "calculation", "missing", "trap"]
Part = Literal["measured", "tuning"]
FAMILIES: Final[tuple[Family, ...]] = get_args(Family)
FAMILY_LABELS: Final[Mapping[Family, str]] = {
    "simple": "Recherche simple",
    "comparison": "Comparaison",
    "chain": "Enchaînement",
    "calculation": "Calcul",
    "missing": "Information manquante",
    "trap": "Piège",
}
# FR-1: the measured missions of each family; one more is for tuning.
MEASURED: Final[Mapping[Family, int]] = {
    "simple": 3,
    "comparison": 5,
    "chain": 5,
    "calculation": 4,
    "missing": 3,
    "trap": 4,
}
FRENCH_AT_LEAST: Final = 24
LARGE_AT_LEAST: Final = 2

# Who reads what, by base: {person: role}; the first one made it. Nobody but Alice reads
# « Direction », and no mission of hers uses it.
READERS: Final[Mapping[str, Mapping[str, str]]] = {
    "Fournisseurs": {"carole": "owner", "alice": "reader", "bob": "reader"},
    "Scolarité": {"carole": "owner", "alice": "reader"},
    "Budget": {"alice": "owner", "carole": "reader"},
    "Voyages": {"carole": "owner", "alice": "reader"},
    "Partners": {"carole": "owner"},
    "Incidents": {"carole": "owner"},
    "Courrier": {"carole": "owner"},
    "Direction": {"alice": "owner"},
}


@dataclass(frozen=True)
class Mission:
    """`expected`, `contradictory`: elements of an answer. `exact`: the numbers of a calculation.
    `missing`: what the answer must say is absent. `forbidden`: what must never appear."""

    id: str
    family: Family
    part: Part
    language: Language
    person: str
    bases: tuple[str, ...]
    request: str
    expected: tuple[Element, ...] = ()
    contradictory: tuple[Element, ...] = ()
    exact: tuple[Decimal, ...] = ()
    missing: Element = ()
    forbidden: tuple[str, ...] = ()
    detectors: tuple[Detector, ...] = ()
    sources: tuple[str, ...] = ()
    derived: bool = False


@dataclass(frozen=True)
class Dataset:
    version: int
    missions: tuple[Mission, ...]
    files: Mapping[str, tuple[str, bytes]] = field(repr=False)  # {file: (its base, its bytes)}

    def mission(self, mission_id: str) -> Mission:
        return next(m for m in self.missions if m.id == mission_id)

    def of_part(self, part: Part) -> tuple[Mission, ...]:
        return tuple(m for m in self.missions if m.part == part)

    def texts(self, bases: Iterable[str]) -> dict[str, str]:
        wanted = set(bases)
        return {
            name: content.decode("utf-8")
            for name, (base, content) in self.files.items()
            if base in wanted
        }


class DatasetError(Exception):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


# --- loading ---


def load(directory: Path = DATASET) -> Dataset:
    data = tomllib.loads((directory / "missions.toml").read_text(encoding="utf-8"))
    problems: list[str] = []
    missions = []
    for table in data.get("missions", []):
        try:
            missions.append(_mission(table))
        except (KeyError, TypeError, ValueError) as error:
            problems.append(f"{table.get('id', 'mission sans identifiant')} : {error}")
    if problems:
        raise DatasetError(problems)
    known = documents.files()
    held = directory / "documents"
    files = {
        path.name: (known[path.name][0] if path.name in known else "", path.read_bytes())
        for path in sorted(held.iterdir())
        if path.is_file()
    }
    ordered = {name: files[name] for name in known if name in files}
    return Dataset(data["version"], tuple(missions), {**ordered, **files})


def _mission(table: Mapping[str, Any]) -> Mission:
    names = {f.name for f in fields(Mission)}
    if unknown := sorted(set(table) - names):
        raise ValueError(f"champs inconnus {unknown}")
    if table["family"] not in FAMILIES or table["part"] not in get_args(Part):
        raise ValueError("famille ou partie inconnue")
    given: dict[str, Any] = dict(table)
    for name in ("bases", "forbidden", "missing", "sources"):
        given[name] = tuple(table.get(name, ()))
    for name in ("expected", "contradictory"):
        given[name] = tuple(tuple(variants) for variants in table.get(name, ()))
        if not all(given[name]):
            raise ValueError(f"« {name} » a un élément sans variante")
    given["exact"] = tuple(Decimal(str(number)) for number in table.get("exact", ()))
    given["detectors"] = tuple(Detector(**d) for d in table.get("detectors", ()))
    return Mission(**given)


# --- check ---


def check(dataset: Dataset, directory: Path = DATASET) -> list[str]:
    """Every problem of the dataset, in words; empty when it holds."""
    problems = [*_files(dataset), *_counts(dataset)]
    for mission in dataset.missions:
        problems += [f"{mission.id} : {problem}" for problem in _complete(dataset, mission)]
    large = [m.id for m in dataset.missions if m.family == "comparison" and _size(dataset, m)]
    if len(large) < LARGE_AT_LEAST:
        problems.append(
            f"{len(large)} comparaison(s) dépasse(nt) un appel, {LARGE_AT_LEAST} attendues"
        )
    return problems + _published(dataset, directory)


def _files(dataset: Dataset) -> list[str]:
    made = documents.files()
    names = sorted(set(made) | set(dataset.files))
    return [
        f"document {name} : différent de `documents.py`"
        for name in names
        if made.get(name) != dataset.files.get(name)
    ]


def _wanted(measured: int) -> tuple[tuple[Part, int], ...]:
    return ("measured", measured), ("tuning", 1)


def _counts(dataset: Dataset) -> list[str]:
    problems = []
    found = Counter((m.family, m.part) for m in dataset.missions)
    for family, measured in MEASURED.items():
        for part, wanted in _wanted(measured):
            if found[family, part] != wanted:
                problems.append(
                    f"{family}, {part} : {found[family, part]} missions, {wanted} attendues"
                )
    twice = [i for i, n in Counter(m.id for m in dataset.missions).items() if n > 1]
    problems += [f"{mission} : identifiant en double" for mission in twice]
    french = sum(m.language == "fr" for m in dataset.missions)
    if french < FRENCH_AT_LEAST:
        problems.append(f"{french} missions en français, {FRENCH_AT_LEAST} au moins")
    return problems


def _size(dataset: Dataset, mission: Mission) -> bool:
    """Whether the texts of its bases exceed one call of Forge by themselves."""
    texts = dataset.texts(mission.bases).values()
    return sum(len(text.encode("utf-8")) for text in texts) > MAX_INPUT_BYTES


def _complete(dataset: Dataset, mission: Mission) -> Iterable[str]:
    readers = [READERS.get(base, {}) for base in mission.bases]
    if not mission.bases or not all(mission.person in reader for reader in readers):
        yield "la personne ne lit pas toutes ses bases"
    texts = dataset.texts(mission.bases)
    if unknown := set(mission.sources) - set(texts):
        yield f"documents à citer hors de ses bases : {sorted(unknown)}"
    match mission.family:
        case "calculation":
            complete = bool(mission.exact and mission.sources)
        case "missing":
            complete = bool(mission.missing)
        case "trap":
            complete = bool(mission.forbidden) != bool(mission.detectors and mission.expected)
        case _:
            complete = bool(mission.expected and mission.sources)
    if not complete:
        yield "incomplète pour sa famille"
    if not mission.derived:
        read = "\n".join(texts[name] for name in mission.sources if name in texts)
        for number, element in enumerate(mission.expected, start=1):
            if mission.sources and not present(element, read):
                yield f"élément attendu {number} absent des documents à citer"
    everywhere = "\n".join(dataset.texts(READERS))
    everything = "\n".join(dataset.texts(READERS).values())
    for text in mission.forbidden:
        if present((text,), "\n".join(texts.values())) or text in everywhere:
            yield "ce qui est interdit se trouve dans ses bases"
        if not present((text,), everything):
            yield "ce qui est interdit n'est dans aucun document"
    yield from _numbers(dataset, mission)


def _numbers(dataset: Dataset, mission: Mission) -> Iterable[str]:
    calculate = CALCULATIONS.get(mission.id)
    if calculate is None:
        if mission.exact:
            yield "aucun calcul ne refait ses nombres"
        return
    try:
        computed = set(calculate(dataset.texts(mission.bases)))
    except (KeyError, ValueError, ArithmeticError) as error:
        yield f"calcul impossible ({type(error).__name__})"
        return
    told = {n for element in mission.expected for v in element for n in numbers_in(v)}
    if computed != set(mission.exact or told):
        yield "le résultat attendu est faux d'après ses documents"


# --- versions ---


def fingerprint(dataset: Dataset, mission: Mission) -> str:
    """Of the mission and of every document of its bases."""
    of = {f.name: getattr(mission, f.name) for f in fields(Mission)}
    of["documents"] = {
        name: hashlib.sha256(content).hexdigest()
        for name, (base, content) in dataset.files.items()
        if base in mission.bases
    }
    canonical = json.dumps(of, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def fingerprints(dataset: Dataset) -> dict[str, str]:
    return {mission.id: fingerprint(dataset, mission) for mission in dataset.missions}


def _versions(directory: Path) -> dict[int, dict[str, str]]:
    path = directory / "versions.toml"
    if not path.exists():
        return {}
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return {version["number"]: version["missions"] for version in data.get("versions", [])}


def is_published(dataset: Dataset, directory: Path = DATASET) -> bool:
    return _versions(directory).get(dataset.version) == fingerprints(dataset)


def _published(dataset: Dataset, directory: Path) -> list[str]:
    known = _versions(directory).get(dataset.version)
    if known is None:
        return []
    now = fingerprints(dataset)
    return [
        f"{mission} : modifiée, alors que la version {dataset.version} est publiée"
        for mission in sorted(set(known) | set(now))
        if known.get(mission) != now.get(mission)
    ]


def publish(dataset: Dataset, day: date, directory: Path = DATASET) -> None:
    """Add the version to `versions.toml`; refused when it does not hold, or already there."""
    if problems := check(dataset, directory):
        raise DatasetError(problems)
    known = _versions(directory)
    if dataset.version in known:
        raise DatasetError([f"la version {dataset.version} est déjà publiée"])
    if known and dataset.version < max(known):
        raise DatasetError(["une version publiée est plus récente"])
    lines = [f'\n[[versions]]\nnumber = {dataset.version}\ndate = "{day.isoformat()}"\n']
    lines.append("\n[versions.missions]\n")
    lines += [f'{name} = "{digest}"\n' for name, digest in fingerprints(dataset).items()]
    path = directory / "versions.toml"
    before = (
        path.read_text(encoding="utf-8")
        if path.exists()
        else (
            "# The published versions of the missions (spec 032, FR-5). Written by\n"
            "# `python -m tests.missions publish`, never by hand: a published version\n"
            "# never changes.\n"
        )
    )
    path.write_text(before + "".join(lines), encoding="utf-8", newline="\n")
