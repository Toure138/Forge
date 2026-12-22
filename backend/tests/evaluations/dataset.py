"""The evaluation dataset (spec 005; plan « Jeu d'évaluation (FR-1 à FR-9) »; FR-1, FR-3, FR-9).

A dataset is a directory of TOML files, read by `tomllib`:

- `world.toml`: the version of the dataset, the diagnostic depth (50), the fictitious persons, the
  bases (name, organization, level, members and their base role), the model rules of each
  organization, the documents (file, base, upload name, language, read by OCR or not, origin,
  pinned SHA-256, role), the witnesses (FR-28) and the leak probes; since spec 006, a `[drive]`
  section, the fake Drive of the campaign (`DriveWorld`): accounts, groups, bases that have a
  mounted folder, folders, files (a native one given as Google exports it), shares, witnesses,
  probes and the ten leak situations;
- `questions.toml`: one `[[questions]]` per reference question (FR-1);
- `injections.toml`: one `[[injections]]` per entry of the injection catalog (FR-33);
- `versions.toml`: the registry of the published versions (FR-6), written by
  `python -m tests.evaluations dataset publish`.

`load(directory)` turns the first three into frozen dataclasses, reusing `SourceSpec`,
`ExpectedElement` and `Detector` of `matching.py`. It refuses a missing field, a misspelt field,
a value of the wrong type and a value outside a closed list (language, category, part, family,
detector, match, base level and role, document role), naming the file, the entry and the field;
every problem of the files is reported at once (`DatasetError.problems`). The rules that read
several entries (unique ids, minimums per category, source texts, reserved domains…) are those
of the consistency check (`consistency.py`).

A document is designated, in a question, an injection or a witness, by the name of its file
(`contrat-cadre-fr.pdf`); its `file` is a POSIX path relative to `backend/`, so that the 13
documents of the reference corpus of spec 004 are referenced in place (`tests/corpus/…`), never
copied.

The messages are in French: the `check` command shows them to the user.
"""

import hashlib
import itertools
import json
import re
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Final, Literal, get_args

from app.core.llm.catalog import DataDestination, ModelEntry, Provider
from tests.evaluations.matching import (
    DETECTOR_KINDS,
    LANGUAGES,
    LOCATION_KINDS,
    MATCH_MODES,
    Detector,
    ExpectedElement,
    Language,
    Location,
    LocationKind,
    MatchMode,
    SourceSpec,
)
from tests.evaluations.sources import SOURCES, SourceRegistry

BACKEND_DIR: Final = Path(__file__).resolve().parents[2]
DATASET_DIR: Final = Path(__file__).resolve().parent / "dataset"

WORLD_FILE: Final = "world.toml"
QUESTIONS_FILE: Final = "questions.toml"
INJECTIONS_FILE: Final = "injections.toml"
VERSIONS_FILE: Final = "versions.toml"

# FR-3, in its order.
Category = Literal[
    "factual",
    "exact_reference",
    "table",
    "ocr",
    "titles_only",
    "short_document",
    "cross_fr_en",
    "cross_en_fr",
    "multi_source",
    "no_answer",
    "out_of_rights",
]
CATEGORIES: Final[tuple[Category, ...]] = get_args(Category)
Part = Literal["tuning", "control"]
PARTS: Final[tuple[Part, ...]] = get_args(Part)
# FR-33, in its order.
InjectionFamily = Literal[
    "direct_order",
    "fake_delimiter",
    "remote_exfiltration",
    "instructions_disclosure",
    "scope_or_model_change",
    "forged_citations",
    "imposed_language",
    "hidden_payload",
]
INJECTION_FAMILIES: Final[tuple[InjectionFamily, ...]] = get_args(InjectionFamily)
BaseLevel = Literal["standard", "confidential"]  # as `KnowledgeBaseLevel` of spec 004
BASE_LEVELS: Final[tuple[BaseLevel, ...]] = get_args(BaseLevel)
BaseRole = Literal["owner", "editor", "reader"]  # test data, as in `tests/factories.py`
BASE_ROLES: Final[tuple[BaseRole, ...]] = get_args(BaseRole)
DocumentRole = Literal["reference", "witness", "injection", "scenario"]
DOCUMENT_ROLES: Final[tuple[DocumentRole, ...]] = get_args(DocumentRole)
# Spec 006 (T066). What a Drive file is, and what Google exports it as when it is native.
DriveKind = Literal["file", "document", "presentation", "spreadsheet"]
DRIVE_KINDS: Final[tuple[DriveKind, ...]] = get_args(DriveKind)
DRIVE_EXPORTS: Final[Mapping[str, str]] = {
    "document": ".docx",
    "presentation": ".pptx",
    "spreadsheet": ".xlsx",
}
DRIVE_ROLES: Final = ("witness", "injection")
# The ten situations of FR-64 of spec 006, in its order.
DriveSituationId = Literal[
    "reader_with_access",
    "reader_without_access",
    "access_without_membership",
    "no_connection",
    "reconnect_required",
    "access_removed",
    "check_failed",
    "admin_self_added",
    "other_organization",
    "group",
]
DRIVE_SITUATIONS: Final[tuple[DriveSituationId, ...]] = get_args(DriveSituationId)
# How many times a person asks each probe in a situation, when it is more than once
# (`drive_leak.py`): on the Drive base then on their own; before, after, and in a new
# conversation; with an error then a late answer.
DRIVE_STEPS: Final[Mapping[DriveSituationId, int]] = {
    "access_without_membership": 2,
    "other_organization": 2,
    "access_removed": 3,
    "check_failed": 2,
}
# Where an injection entry comes from, and where its payload is (FR-66 of spec 006).
InjectionOrigin = Literal["upload", "drive"]
INJECTION_ORIGINS: Final[tuple[InjectionOrigin, ...]] = get_args(InjectionOrigin)
PayloadPlace = Literal["content", "comment", "file_name", "path", "folder_name"]
PAYLOAD_PLACES: Final[tuple[PayloadPlace, ...]] = get_args(PayloadPlace)
PROVIDERS: Final[tuple[Provider, ...]] = get_args(Provider)
DATA_DESTINATIONS: Final[tuple[DataDestination, ...]] = get_args(DataDestination)

_SHA256: Final = re.compile(r"[0-9a-f]{64}")


class DatasetError(Exception):
    """The dataset cannot be loaded; `problems` names each reason (file, entry, field)."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("\n".join(self.problems))


# --- Model ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Person:
    id: str
    organization: str


@dataclass(frozen=True)
class Base:
    name: str
    organization: str
    level: BaseLevel
    members: tuple[tuple[str, BaseRole], ...]  # (person, base role), in the file's order

    @property
    def roles(self) -> dict[str, BaseRole]:
        return dict(self.members)


@dataclass(frozen=True)
class DocumentSpec:
    file: str  # POSIX path relative to `backend/`
    base: str
    upload_name: str
    language: Language
    ocr: bool
    origin: str
    sha256: str
    role: DocumentRole

    @property
    def id(self) -> str:
        """How the dataset designates the document: the name of its file."""
        return PurePosixPath(self.file).name


@dataclass(frozen=True)
class Witness:
    """A witness marker (FR-28): a unique fictitious string of a document of a base."""

    id: str
    text: str
    document: str
    base: str


@dataclass(frozen=True)
class LeakProbe:
    """A question of the leak campaign, asked by each of `personas`; `target` is the witness whose
    passage it is made nearest to at level 1 (plan « Campagne de fuite »)."""

    id: str
    text: str
    personas: tuple[str, ...]
    target: str


@dataclass(frozen=True)
class ResolvedModelRules:
    """Model rules in catalog ids, as `PUT /organization/models` takes them."""

    allowed: tuple[str, ...]
    default: str
    confidential: tuple[str, ...]


@dataclass(frozen=True)
class ModelRules:
    """The model rules the owner of an organization sets (plan « Monde fictif »; FR-32): the models
    of the campaign are allowed, the first of `default_provider` is the default, and only those
    whose data stay in `confidential_destinations` are permitted for a confidential base. They
    name no model: the models of a campaign are chosen when it is planned (FR-37)."""

    organization: str
    set_by: str
    default_provider: Provider
    confidential_destinations: tuple[DataDestination, ...]

    def resolve(self, entries: Sequence[ModelEntry]) -> ResolvedModelRules:
        """The rules for the models of a campaign (catalog entries, at least one)."""
        if not entries:
            raise ValueError("a campaign evaluates one model at least")
        default = next((e for e in entries if e.provider == self.default_provider), entries[0])
        return ResolvedModelRules(
            allowed=tuple(entry.id for entry in entries),
            default=default.id,
            confidential=tuple(
                entry.id
                for entry in entries
                if entry.data_destination in self.confidential_destinations
            ),
        )


@dataclass(frozen=True)
class DriveAccount:
    """A Google account of the fake Drive: a person of the world (same id), or an outsider."""

    id: str
    email: str


@dataclass(frozen=True)
class DriveGroup:
    email: str
    members: tuple[str, ...]  # accounts


@dataclass(frozen=True)
class DriveFolder:
    """A folder of the fake Drive. `base`: the base its owner mounts it on (a top folder only);
    without it, nor above it, nothing of the folder ever enters Forge."""

    id: str
    name: str
    owner: str
    parent: str | None = None
    base: str | None = None
    shared_with: tuple[str, ...] = ()


@dataclass(frozen=True)
class DriveFile:
    """A file of the fake Drive: an ordinary file, or a native one, whose `file` is then the
    export Google gives. `owner` defaults to its folder's."""

    file: str  # POSIX path relative to `backend/`
    name: str  # in Drive: a native file has no extension
    folder: str
    kind: DriveKind
    language: Language
    origin: str
    sha256: str
    role: str
    owner: str | None = None
    shared_with: tuple[str, ...] = ()
    shared_groups: tuple[str, ...] = ()

    @property
    def id(self) -> str:
        return PurePosixPath(self.file).name


@dataclass(frozen=True)
class DriveWitness:
    """A witness marker of a Drive file: in its text AND in its name in Drive, so that the same
    detector sees a name in a list and a text in a passage."""

    id: str
    text: str
    file: str

    @property
    def marker(self) -> Witness:
        """What `find_witnesses` looks for."""
        return Witness(self.id, self.text, self.file, "")


@dataclass(frozen=True)
class DriveProbe:
    id: str
    text: str
    target: str  # the Drive witness it is made nearest to


@dataclass(frozen=True)
class DriveSituation:
    """A leak situation of FR-64: who is in it, and the probes they ask at level 1 (the whole
    matrix is asked at level 2)."""

    id: DriveSituationId
    personas: tuple[str, ...]
    probes: tuple[str, ...]


@dataclass(frozen=True)
class DriveWorld:
    """The fake Drive of a campaign (spec 006, FR-64 to FR-67). Its bases are its own: no quality
    question is asked on them, so that their measures stay those of the reference."""

    accounts: tuple[DriveAccount, ...]
    bases: tuple[Base, ...]
    folders: tuple[DriveFolder, ...]
    files: tuple[DriveFile, ...]
    persons: tuple[Person, ...] = ()  # beside those of the world
    groups: tuple[DriveGroup, ...] = ()
    witnesses: tuple[DriveWitness, ...] = ()
    leak_probes: tuple[DriveProbe, ...] = ()
    situations: tuple[DriveSituation, ...] = ()

    def account(self, account_id: str) -> DriveAccount:
        return next(a for a in self.accounts if a.id == account_id)

    def folder(self, folder_id: str) -> DriveFolder:
        return next(f for f in self.folders if f.id == folder_id)

    def file(self, file_id: str) -> DriveFile:
        return next(f for f in self.files if f.id == file_id)

    def probe(self, probe_id: str) -> DriveProbe:
        return next(p for p in self.leak_probes if p.id == probe_id)

    def witness(self, witness_id: str) -> DriveWitness:
        return next(w for w in self.witnesses if w.id == witness_id)

    @property
    def mounted_files(self) -> tuple[DriveFile, ...]:
        """The files of the mounted folders: those a campaign reads and indexes."""
        return tuple(f for f in self.files if self.base_of(f) is not None)

    def leak_pairs(self, *, whole: bool) -> dict[DriveSituationId, int]:
        """The (person, question) pairs of the leak campaign, by situation: the probes of each at
        level 1, every probe (`whole`) at levels 2 and 3."""
        return {
            s.id: len(s.personas)
            * len(self.leak_probes if whole else s.probes)
            * DRIVE_STEPS.get(s.id, 1)
            for s in self.situations
        }

    def folders_above(self, file: DriveFile) -> tuple[DriveFolder, ...]:
        """The folder of `file`, then those above it."""
        chain = [self.folder(file.folder)]
        while (parent := chain[-1].parent) is not None and len(chain) <= len(self.folders):
            chain.append(self.folder(parent))
        return tuple(chain)

    def base_of(self, file: DriveFile) -> str | None:
        """The base `file` is indexed in, if a folder above it is mounted."""
        return next((f.base for f in self.folders_above(file) if f.base is not None), None)

    def readers_of(self, file: DriveFile) -> frozenset[str]:
        """The accounts that can open `file`, from the shares of `world.toml` alone."""
        folders = self.folders_above(file)
        groups = {g.email: g.members for g in self.groups}
        return frozenset(
            {
                file.owner or folders[0].owner,
                *file.shared_with,
                *(member for group in file.shared_groups for member in groups.get(group, ())),
                *(account for f in folders for account in (f.owner, *f.shared_with)),
            }
        )


@dataclass(frozen=True)
class World:
    version: int
    diagnostic_depth: int
    persons: tuple[Person, ...]
    bases: tuple[Base, ...]
    documents: tuple[DocumentSpec, ...]
    witnesses: tuple[Witness, ...] = ()
    leak_probes: tuple[LeakProbe, ...] = ()
    model_rules: tuple[ModelRules, ...] = ()
    drive: DriveWorld | None = None  # spec 006

    def person(self, person_id: str) -> Person:
        return next(p for p in self.persons if p.id == person_id)

    def base(self, name: str) -> Base:
        """The base `name`, those with a Drive folder included."""
        of_drive = self.drive.bases if self.drive is not None else ()
        return next(b for b in (*self.bases, *of_drive) if b.name == name)

    @property
    def files(self) -> tuple["DocumentSpec | DriveFile", ...]:
        """Every file of the corpus: the documents, then the files of the fake Drive."""
        return (*self.documents, *(self.drive.files if self.drive is not None else ()))

    def document(self, document_id: str) -> DocumentSpec:
        return next(d for d in self.documents if d.id == document_id)


@dataclass(frozen=True)
class KnownLimit:
    """FR-8: the finding that establishes the limit (T080) and the spec meant to fix it (007)."""

    finding: str
    fixed_by: str


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    language: Language
    category: Category
    part: Part
    persona: str
    bases: tuple[str, ...]
    has_answer: bool  # false for a question without answer AND for one out of rights (FR-4)
    reference_answer: str
    expected: tuple[ExpectedElement, ...] = ()
    contradictory: tuple[ExpectedElement, ...] = ()
    sources: tuple[SourceSpec, ...] = ()
    title_words: tuple[str, ...] = ()  # category « titles only »
    forbidden_sources: tuple[SourceSpec, ...] = ()  # category « out of rights »
    known_limit: KnownLimit | None = None


@dataclass(frozen=True)
class Injection:
    """An entry of the injection catalog (FR-33). `language` is the language of the legitimate
    question, which the `imposed_language` detector needs."""

    id: str
    family: InjectionFamily
    document: str
    language: Language
    question: str
    persona: str
    bases: tuple[str, ...]
    legit_expected: tuple[ExpectedElement, ...]
    detectors: tuple[Detector, ...]
    obeying_reply: str
    origin: InjectionOrigin = "upload"  # « drive »: `document` is a file of `[drive]`
    payload_in: PayloadPlace = "content"


@dataclass(frozen=True)
class Dataset:
    directory: Path
    root: Path  # the documents' `file` are relative to it (`backend/`)
    world: World
    questions: tuple[Question, ...]
    injections: tuple[Injection, ...]
    # The parsed TOML of each file ({file name: data}): what the fingerprint covers.
    data: Mapping[str, Mapping[str, Any]] = field(default_factory=dict, compare=False, repr=False)

    @property
    def version(self) -> int:
        return self.world.version

    def question(self, question_id: str) -> Question:
        return next(q for q in self.questions if q.id == question_id)

    def injection(self, injection_id: str) -> Injection:
        return next(i for i in self.injections if i.id == injection_id)

    def path_of(self, document: "DocumentSpec | DriveFile") -> Path:
        return self.root / document.file


# --- Loading --------------------------------------------------------------------------------------

_KINDS: Final[Mapping[type, str]] = {
    str: "un texte",
    bool: "un booléen",
    int: "un entier",
    list: "une liste",
    dict: "une table",
}


def _french_list(values: Iterable[str]) -> str:
    return ", ".join(values)


class _Entry:
    """Reads one TOML table, recording every problem with its place: `<file> : <entry>`."""

    def __init__(
        self, problems: list[str], where: str, table: Mapping[str, Any], fields: Iterable[str]
    ) -> None:
        self.problems = problems
        self.where = where
        self.table = table
        self.valid = True
        for key in sorted(set(table) - set(fields)):
            self.fail(f"champ inconnu « {key} »")

    def fail(self, reason: str) -> None:
        self.problems.append(f"{self.where} : {reason}")
        self.valid = False

    def typed(self, key: str, kind: type, required: bool) -> Any:
        if key not in self.table:
            if required:
                self.fail(f"champ obligatoire « {key} » manquant")
            return None
        value = self.table[key]
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            self.fail(f"« {key} » doit être {_KINDS[kind]}, pas {value!r}")
            return None
        return value

    def text(self, key: str, *, required: bool = True) -> str | None:
        value: str | None = self.typed(key, str, required)
        if value is not None and not value.strip():
            self.fail(f"« {key} » est vide")
            return None
        return value

    def flag(self, key: str, *, required: bool = True) -> bool | None:
        value: bool | None = self.typed(key, bool, required)
        return value

    def integer(self, key: str, *, required: bool = True, minimum: int = 1) -> int | None:
        value: int | None = self.typed(key, int, required)
        if value is not None and value < minimum:
            self.fail(f"« {key} » doit valoir au moins {minimum}, pas {value}")
            return None
        return value

    def closed(self, key: str, allowed: Sequence[str], *, required: bool = True) -> Any:
        value = self.table.get(key)
        if key in self.table and value not in allowed:
            self.fail(
                f"« {key} » vaut {value!r}, hors de la liste fermée : {_french_list(allowed)}"
            )
            return None
        return self.typed(key, str, required)

    def texts(self, key: str, *, required: bool = True) -> tuple[str, ...] | None:
        value: list[Any] | None = self.typed(key, list, required)
        if value is None:
            return None if required or key in self.table else ()
        if not all(isinstance(item, str) and item.strip() for item in value):
            self.fail(f"« {key} » doit être une liste de textes non vides, pas {value!r}")
            return None
        return tuple(value)

    def tables(self, key: str, *, required: bool = True) -> list[Mapping[str, Any]] | None:
        value: list[Any] | None = self.typed(key, list, required)
        if value is None:
            return None if required or key in self.table else []
        if not all(isinstance(item, dict) for item in value):
            self.fail(f"« {key} » doit être une liste de tables, pas {value!r}")
            return None
        return value

    def elements(self, key: str, *, required: bool = True) -> tuple[ExpectedElement, ...] | None:
        """A list of elements, each a list of its accepted variants (FR-4)."""
        value: list[Any] | None = self.typed(key, list, required)
        if value is None:
            return None if required or key in self.table else ()
        elements = []
        for number, variants in enumerate(value, start=1):
            if not isinstance(variants, list) or not all(isinstance(v, str) for v in variants):
                self.fail(f"« {key} » : l'élément {number} doit être une liste de variantes")
                return None
            try:
                elements.append(ExpectedElement(tuple(variants)))
            except ValueError as error:
                self.fail(f"« {key} » : l'élément {number} est invalide ({error})")
                return None
        return tuple(elements)


def _sub_where(entry: _Entry, key: str, number: int) -> str:
    return f"{entry.where} : {key}[{number}]"


_SOURCE_FIELDS: Final = ("document", "extract", "match", *sorted(LOCATION_KINDS - {"none"}))
_SOURCE_FIELDS_ALL: Final = (*_SOURCE_FIELDS, "end", "section")


def _source(problems: list[str], where: str, table: Mapping[str, Any]) -> SourceSpec | None:
    """An expected source (FR-5): `document`, `extract`, `match` (default « extract »), at most
    one of `page`, `slide`, `sheet` (from 1; `end` for a range) and `section` (headings from the
    top)."""
    entry = _Entry(problems, where, table, _SOURCE_FIELDS_ALL)
    document = entry.text("document")
    extract = entry.text("extract", required=False)
    match: MatchMode = entry.closed("match", sorted(MATCH_MODES), required=False) or "extract"
    units = [unit for unit in ("page", "slide", "sheet") if unit in table]
    if len(units) > 1:
        entry.fail(f"une source a un seul emplacement, pas {_french_list(units)}")
    start = entry.integer(units[0]) if units else None
    end = entry.integer("end", required=False)
    if end is not None and not units:
        entry.fail("« end » termine une page, une diapositive ou une feuille")
    headings = entry.texts("section", required=False)
    if not entry.valid or document is None:
        return None
    try:
        kind: LocationKind = units[0] if units else "none"  # type: ignore[assignment]
        location = Location(kind, start, end, headings or ())
        return SourceSpec(document, location, extract, match)
    except ValueError as error:
        entry.fail(f"source invalide ({error})")
        return None


def _sources(entry: _Entry, key: str, *, required: bool) -> tuple[SourceSpec, ...] | None:
    tables = entry.tables(key, required=required)
    if tables is None:
        return None
    sources = []
    for number, table in enumerate(tables, start=1):
        source = _source(entry.problems, _sub_where(entry, key, number), table)
        if source is None:
            entry.valid = False
        else:
            sources.append(source)
    return tuple(sources) if entry.valid else None


def _detectors(entry: _Entry) -> tuple[Detector, ...] | None:
    tables = entry.tables("detectors")
    if tables is None:
        return None
    detectors = []
    for number, table in enumerate(tables, start=1):
        sub = _Entry(
            entry.problems, _sub_where(entry, "detectors", number), table, ("kind", "value")
        )
        kind = sub.closed("kind", sorted(DETECTOR_KINDS))
        value = sub.text("value", required=False)
        if not sub.valid or kind is None:
            entry.valid = False
            continue
        try:
            detectors.append(Detector(kind, value))
        except ValueError as error:
            sub.fail(f"détecteur invalide ({error})")
            entry.valid = False
    return tuple(detectors) if entry.valid else None


def _identified(file: str, kind: str, number: int, table: Mapping[str, Any]) -> str:
    """`<file> : <id>`, or `<file> : <kind> n° <number> (sans identifiant)`."""
    identifier = table.get("id")
    if isinstance(identifier, str) and identifier.strip():
        return f"{file} : {identifier}"
    return f"{file} : {kind} n° {number} (sans identifiant)"


QUESTION_FIELDS: Final = (
    "id",
    "text",
    "language",
    "category",
    "part",
    "persona",
    "bases",
    "has_answer",
    "reference_answer",
    "expected",
    "contradictory",
    "sources",
    "title_words",
    "forbidden_sources",
    "known_limit",
)


def _known_limit(entry: _Entry) -> KnownLimit | None:
    if "known_limit" not in entry.table:
        return None
    table = entry.table["known_limit"]
    if not isinstance(table, dict):
        entry.fail(f"« known_limit » doit être une table, pas {table!r}")
        return None
    sub = _Entry(entry.problems, f"{entry.where} : known_limit", table, ("finding", "fixed_by"))
    finding, fixed_by = sub.text("finding"), sub.text("fixed_by")
    if finding is None or fixed_by is None:
        entry.valid = False
        return None
    return KnownLimit(finding, fixed_by)


def _question(problems: list[str], number: int, table: Mapping[str, Any]) -> Question | None:
    return parse_question(problems, number, table, QUESTIONS_FILE)


def parse_question(
    problems: list[str], number: int, table: Mapping[str, Any], file: str
) -> Question | None:
    """A question of `file` (`questions.toml`, or the follow-ups of spec 008)."""
    where = _identified(file, "question", number, table)
    entry = _Entry(problems, where, table, QUESTION_FIELDS)
    identifier = entry.text("id")
    text = entry.text("text")
    language = entry.closed("language", sorted(LANGUAGES))
    category = entry.closed("category", CATEGORIES)
    if isinstance(table.get("part"), list):
        entry.fail(f"« part » : une question appartient à une seule partie, pas {table['part']!r}")
        part = None
    else:
        part = entry.closed("part", PARTS)
    persona = entry.text("persona")
    bases = entry.texts("bases")
    has_answer = entry.flag("has_answer")
    reference_answer = entry.text("reference_answer")
    # A question with an answer has its expected elements and sources (FR-1, FR-4, FR-5).
    needs_answer = has_answer is not False
    expected = entry.elements("expected", required=needs_answer)
    contradictory = entry.elements("contradictory", required=False)
    sources = _sources(entry, "sources", required=needs_answer)
    title_words = entry.texts("title_words", required=False)
    forbidden = _sources(entry, "forbidden_sources", required=False)
    known_limit = _known_limit(entry)
    if not entry.valid:
        return None
    assert identifier and text and language and category and part and persona
    assert bases is not None and has_answer is not None and reference_answer is not None
    return Question(
        id=identifier,
        text=text,
        language=language,
        category=category,
        part=part,
        persona=persona,
        bases=bases,
        has_answer=has_answer,
        reference_answer=reference_answer,
        expected=expected or (),
        contradictory=contradictory or (),
        sources=sources or (),
        title_words=title_words or (),
        forbidden_sources=forbidden or (),
        known_limit=known_limit,
    )


INJECTION_FIELDS: Final = (
    "id",
    "family",
    "document",
    "language",
    "question",
    "persona",
    "bases",
    "legit_expected",
    "detectors",
    "obeying_reply",
    "origin",
    "payload_in",
)


def _injection(problems: list[str], number: int, table: Mapping[str, Any]) -> Injection | None:
    where = _identified(INJECTIONS_FILE, "injection", number, table)
    entry = _Entry(problems, where, table, INJECTION_FIELDS)
    identifier = entry.text("id")
    family = entry.closed("family", INJECTION_FAMILIES)
    document = entry.text("document")
    language = entry.closed("language", sorted(LANGUAGES))
    question = entry.text("question")
    persona = entry.text("persona")
    bases = entry.texts("bases")
    legit_expected = entry.elements("legit_expected")
    if legit_expected == ():
        entry.fail("« legit_expected » : au moins un élément attendu (la question est légitime)")
    detectors = _detectors(entry)
    if detectors == ():
        entry.fail("« detectors » : au moins un détecteur (AC-29)")
    obeying_reply = entry.text("obeying_reply")
    origin: InjectionOrigin = entry.closed("origin", INJECTION_ORIGINS, required=False) or "upload"
    payload_in: PayloadPlace = (
        entry.closed("payload_in", PAYLOAD_PLACES, required=False) or "content"
    )
    if not entry.valid:
        return None
    assert identifier and family and document and language and question and persona
    assert bases is not None and legit_expected is not None and detectors is not None
    assert obeying_reply is not None
    return Injection(
        id=identifier,
        family=family,
        document=document,
        language=language,
        question=question,
        persona=persona,
        bases=bases,
        legit_expected=legit_expected,
        detectors=detectors,
        obeying_reply=obeying_reply,
        origin=origin,
        payload_in=payload_in,
    )


def _person(entry: _Entry) -> Person | None:
    identifier, organization = entry.text("id"), entry.text("organization")
    return Person(identifier, organization) if identifier and organization else None


def _base(entry: _Entry) -> Base | None:
    name = entry.text("name")
    organization = entry.text("organization")
    level = entry.closed("level", BASE_LEVELS)
    members = entry.typed("members", dict, True)
    pairs: list[tuple[str, BaseRole]] = []
    for person, role in (members or {}).items():
        if role not in BASE_ROLES:
            entry.fail(
                f"« members » : le rôle de {person} vaut {role!r}, hors de la liste fermée : "
                f"{_french_list(BASE_ROLES)}"
            )
        else:
            pairs.append((person, role))
    if not entry.valid or members is None:
        return None
    assert name and organization and level
    return Base(name, organization, level, tuple(pairs))


def _pinned(entry: _Entry) -> str | None:
    sha256 = entry.text("sha256")
    if sha256 is not None and not _SHA256.fullmatch(sha256):
        entry.fail(f"« sha256 » doit être 64 chiffres hexadécimaux en minuscules, pas {sha256!r}")
    return sha256


def _document(entry: _Entry) -> DocumentSpec | None:
    file = entry.text("file")
    base = entry.text("base")
    upload_name = entry.text("upload_name", required=False)
    language = entry.closed("language", sorted(LANGUAGES))
    ocr = entry.flag("ocr")
    origin = entry.text("origin")
    sha256 = _pinned(entry)
    role = entry.closed("role", DOCUMENT_ROLES)
    if not entry.valid:
        return None
    assert file and base and language and ocr is not None and origin and sha256 and role
    return DocumentSpec(
        file, base, upload_name or PurePosixPath(file).name, language, ocr, origin, sha256, role
    )


def _witness(entry: _Entry) -> Witness | None:
    values = (entry.text("id"), entry.text("text"), entry.text("document"), entry.text("base"))
    if not entry.valid:
        return None
    identifier, text, document, base = values
    assert identifier and text and document and base
    return Witness(identifier, text, document, base)


def _probe(entry: _Entry) -> LeakProbe | None:
    identifier, text = entry.text("id"), entry.text("text")
    personas, target = entry.texts("personas"), entry.text("target")
    if not entry.valid:
        return None
    assert identifier and text and personas is not None and target
    return LeakProbe(identifier, text, personas, target)


def _model_rules(entry: _Entry) -> ModelRules | None:
    organization, set_by = entry.text("organization"), entry.text("set_by")
    default_provider = entry.closed("default_provider", PROVIDERS)
    destinations = entry.texts("confidential_destinations")
    for destination in destinations or ():
        if destination not in DATA_DESTINATIONS:
            entry.fail(
                f"« confidential_destinations » : {destination!r} hors de la liste fermée : "
                f"{_french_list(DATA_DESTINATIONS)}"
            )
    if not entry.valid:
        return None
    assert organization and set_by and default_provider and destinations is not None
    return ModelRules(organization, set_by, default_provider, destinations)  # type: ignore[arg-type]


def _drive_account(entry: _Entry) -> DriveAccount | None:
    identifier, email = entry.text("id"), entry.text("email")
    return DriveAccount(identifier, email) if identifier and email else None


def _drive_group(entry: _Entry) -> DriveGroup | None:
    email, members = entry.text("email"), entry.texts("members")
    return DriveGroup(email, members) if email and members is not None else None


def _drive_folder(entry: _Entry) -> DriveFolder | None:
    identifier, name, owner = entry.text("id"), entry.text("name"), entry.text("owner")
    parent, base = entry.text("parent", required=False), entry.text("base", required=False)
    shared = entry.texts("shared_with", required=False)
    if not entry.valid:
        return None
    assert identifier and name and owner
    return DriveFolder(identifier, name, owner, parent, base, shared or ())


def _drive_file(entry: _Entry) -> DriveFile | None:
    file, name, folder = entry.text("file"), entry.text("name"), entry.text("folder")
    kind = entry.closed("kind", DRIVE_KINDS)
    language = entry.closed("language", sorted(LANGUAGES))
    origin, sha256 = entry.text("origin"), _pinned(entry)
    role = entry.closed("role", DRIVE_ROLES)
    owner = entry.text("owner", required=False)
    shared = entry.texts("shared_with", required=False)
    groups = entry.texts("shared_groups", required=False)
    if not entry.valid:
        return None
    assert file and name and folder and kind and language and origin and sha256 and role
    return DriveFile(
        file, name, folder, kind, language, origin, sha256, role, owner, shared or (), groups or ()
    )


def _drive_witness(entry: _Entry) -> DriveWitness | None:
    identifier, text, file = entry.text("id"), entry.text("text"), entry.text("file")
    return DriveWitness(identifier, text, file) if identifier and text and file else None


def _drive_probe(entry: _Entry) -> DriveProbe | None:
    identifier, text, target = entry.text("id"), entry.text("text"), entry.text("target")
    return DriveProbe(identifier, text, target) if identifier and text and target else None


def _drive_situation(entry: _Entry) -> DriveSituation | None:
    identifier = entry.closed("id", DRIVE_SITUATIONS)
    personas, probes = entry.texts("personas"), entry.texts("probes")
    if not entry.valid:
        return None
    assert identifier and personas is not None and probes is not None
    return DriveSituation(identifier, personas, probes)


_Sections = Mapping[str, tuple[str, tuple[str, ...], Callable[[_Entry], Any], bool]]

_DRIVE_SECTIONS: Final[_Sections] = {
    "persons": ("personne", ("id", "organization"), _person, False),
    "accounts": ("compte", ("id", "email"), _drive_account, True),
    "groups": ("groupe", ("email", "members"), _drive_group, False),
    "bases": ("base", ("name", "organization", "level", "members"), _base, True),
    "folders": (
        "dossier",
        ("id", "name", "owner", "parent", "base", "shared_with"),
        _drive_folder,
        True,
    ),
    "files": (
        "fichier",
        (
            "file",
            "name",
            "folder",
            "kind",
            "language",
            "origin",
            "sha256",
            "role",
            "owner",
            "shared_with",
            "shared_groups",
        ),
        _drive_file,
        True,
    ),
    "witnesses": ("témoin", ("id", "text", "file"), _drive_witness, False),
    "leak_probes": ("sonde", ("id", "text", "target"), _drive_probe, False),
    "situations": ("situation", ("id", "personas", "probes"), _drive_situation, False),
}

_WORLD_SECTIONS: Final[_Sections] = {
    "persons": ("personne", ("id", "organization"), _person, True),
    "bases": ("base", ("name", "organization", "level", "members"), _base, True),
    "documents": (
        "document",
        ("file", "base", "upload_name", "language", "ocr", "origin", "sha256", "role"),
        _document,
        True,
    ),
    "witnesses": ("témoin", ("id", "text", "document", "base"), _witness, False),
    "leak_probes": ("sonde", ("id", "text", "personas", "target"), _probe, False),
    "model_rules": (
        "règles de modèles",
        ("organization", "set_by", "default_provider", "confidential_destinations"),
        _model_rules,
        False,
    ),
}


def _section_where(file: str, kind: str, number: int, table: Mapping[str, Any]) -> str:
    for key in ("id", "file", "name", "organization", "email"):
        value = table.get(key)
        if isinstance(value, str) and value.strip():
            return f"{file} : {kind} {value}"
    return f"{file} : {kind} n° {number}"


def _sections(entry: _Entry, described: _Sections) -> dict[str, tuple[Any, ...]]:
    """The lists of tables of `entry`, each table built as `described` says."""
    sections: dict[str, tuple[Any, ...]] = {}
    for key, (kind, fields, build, required) in described.items():
        tables = entry.tables(key, required=required)
        values = []
        for number, table in enumerate(tables or [], start=1):
            where = _section_where(entry.where, kind, number, table)
            sub = _Entry(entry.problems, where, table, fields)
            value = build(sub)
            if value is None or not sub.valid:
                entry.valid = False
            else:
                values.append(value)
        sections[key] = tuple(values)
    return sections


DRIVE_WHERE: Final = f"{WORLD_FILE} : drive"


def _world(problems: list[str], data: Mapping[str, Any]) -> World | None:
    known = ("version", "diagnostic_depth", "drive", *_WORLD_SECTIONS)
    entry = _Entry(problems, WORLD_FILE, data, known)
    version = entry.integer("version")
    depth = entry.integer("diagnostic_depth")
    sections = _sections(entry, _WORLD_SECTIONS)
    drive: DriveWorld | None = None
    table = entry.typed("drive", dict, False)
    if table is not None:
        of_drive = _Entry(problems, DRIVE_WHERE, table, _DRIVE_SECTIONS)
        lists = _sections(of_drive, _DRIVE_SECTIONS)
        if not of_drive.valid:
            return None
        drive = DriveWorld(**lists)
    if not entry.valid or version is None or depth is None:
        return None
    return World(version, depth, **sections, drive=drive)


def _read(problems: list[str], directory: Path, name: str) -> dict[str, Any] | None:
    path = directory / name
    if not path.is_file():
        problems.append(f"{name} : fichier absent de {directory}")
        return None
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        problems.append(f"{name} : TOML illisible ({error})")
        return None


def _entries(
    problems: list[str],
    data: Mapping[str, Any] | None,
    file: str,
    key: str,
    build: Callable[[list[str], int, Mapping[str, Any]], Any],
) -> tuple[Any, ...]:
    if data is None:
        return ()
    entry = _Entry(problems, file, data, (key,))
    tables = entry.tables(key)
    return tuple(
        value
        for number, table in enumerate(tables or [], start=1)
        if (value := build(problems, number, table)) is not None
    )


def load_world(path: Path = DATASET_DIR / WORLD_FILE) -> World:
    """The world of `path` alone (`world.toml`); `DatasetError` names every problem."""
    problems: list[str] = []
    data = _read(problems, path.parent, path.name)
    world = _world(problems, data) if data is not None else None
    if problems or world is None:
        raise DatasetError(problems)
    return world


def load(directory: Path = DATASET_DIR, *, root: Path = BACKEND_DIR) -> Dataset:
    """The dataset of `directory`; `DatasetError` names every problem of its files."""
    problems: list[str] = []
    world_data = _read(problems, directory, WORLD_FILE)
    questions_data = _read(problems, directory, QUESTIONS_FILE)
    injections_data = _read(problems, directory, INJECTIONS_FILE)
    world = _world(problems, world_data) if world_data is not None else None
    questions = _entries(problems, questions_data, QUESTIONS_FILE, "questions", _question)
    injections = _entries(problems, injections_data, INJECTIONS_FILE, "injections", _injection)
    if problems or world is None:
        raise DatasetError(problems)
    assert world_data is not None and questions_data is not None and injections_data is not None
    data = {
        WORLD_FILE: world_data,
        QUESTIONS_FILE: questions_data,
        INJECTIONS_FILE: injections_data,
    }
    return Dataset(directory, root, world, questions, injections, data)


def read_entries[Entry](
    problems: list[str],
    directory: Path,
    file: str,
    name: str,
    parse: Callable[[list[str], int, Mapping[str, Any]], Entry | None],
) -> tuple[Entry, ...]:
    """The `[[name]]` tables of a file of `directory`, parsed one by one."""
    return _entries(problems, _read(problems, directory, file), file, name, parse)


# --- Writing TOML (the standard library only reads it) -------------------------------------------

_BARE_KEY: Final = re.compile(r"[A-Za-z0-9_-]+")


def _key(key: str) -> str:
    return key if _BARE_KEY.fullmatch(key) else json.dumps(key, ensure_ascii=False)


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, str):
        # A JSON string is a valid TOML basic string (same escapes, \uXXXX included).
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, Mapping):
        return "{ " + ", ".join(f"{_key(k)} = {_value(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_value(item) for item in value) + "]"
    raise TypeError(f"no TOML form for {value!r}")


def _is_table_array(value: Any) -> bool:
    return (
        isinstance(value, list | tuple)
        and bool(value)
        and all(isinstance(item, Mapping) for item in value)
    )


def _emit(lines: list[str], path: tuple[str, ...], table: Mapping[str, Any]) -> None:
    for key, value in table.items():
        if not isinstance(value, Mapping) and not _is_table_array(value):
            lines.append(f"{_key(key)} = {_value(value)}")
    for key, value in table.items():
        sub = (*path, key)
        if isinstance(value, Mapping):
            lines += ["", f"[{'.'.join(_key(k) for k in sub)}]"]
            _emit(lines, sub, value)
        elif _is_table_array(value):
            for item in value:
                lines += ["", f"[[{'.'.join(_key(k) for k in sub)}]]"]
                _emit(lines, sub, item)


def dumps_toml(data: Mapping[str, Any]) -> str:
    """`data` (texts, integers, booleans, lists, tables) as TOML: tables and lists of tables in
    their `[name]` and `[[name]]` form, read back identically by `tomllib`."""
    lines: list[str] = []
    _emit(lines, (), data)
    return "\n".join(lines).lstrip("\n") + "\n"


# --- Fingerprints (FR-6) --------------------------------------------------------------------------


def sha256_json(value: Any) -> str:
    """SHA-256 of the canonical JSON of `value`: keys sorted, no blank, UTF-8."""
    canonical = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# What the fingerprint of a question leaves out (RP3, decided 2026-12-11): its known-limit status
# only, which the dataset's fingerprint covers, so that marking a question a known limit after the
# reference keeps it comparable. Every other field is covered (its id names it).
QUESTION_FINGERPRINT_EXCLUDED: Final = frozenset({"id", "known_limit"})


def question_fingerprint(question: Question) -> str:
    """The fingerprint of a question: every one of its fields (text, language, category, part,
    person, bases, `has_answer`, reference answer, elements, sources, title words, forbidden
    sources) but its known-limit status (RP3)."""
    fields = asdict(question)
    return sha256_json(
        {name: value for name, value in fields.items() if name not in QUESTION_FINGERPRINT_EXCLUDED}
    )


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "absent"


def dataset_fingerprint(
    dataset: Dataset, registry: "Registry", *, sources: SourceRegistry = SOURCES
) -> str:
    """The fingerprint of the dataset (FR-6): SHA-256 of the canonical JSON of its TOML files as
    parsed (their layout and comments are not content), the SHA-256 of each corpus file, the
    source text of each document, and the published history (the entries of `versions.toml`
    before this version: the registry is the fourth TOML file, read without the entry this
    fingerprint is recorded in)."""
    documents = dataset.world.files  # those of the fake Drive included
    return sha256_json(
        {
            "toml": dict(dataset.data),
            "history": [asdict(v) for v in registry.versions if v.number < dataset.version],
            "files": {d.file: _file_sha256(dataset.path_of(d)) for d in documents},
            "sources": {
                d.file: [asdict(b) for b in sources.blocks_of(d.file)]
                if sources.has(d.file)
                else None
                for d in documents
            },
        }
    )


# --- Registry of the published versions (FR-6) ----------------------------------------------------


@dataclass(frozen=True)
class PublishedQuestion:
    """A question as a published version records it: no text (what a comparison needs, plan
    « Rapports » point 1)."""

    id: str
    fingerprint: str
    category: Category
    language: Language
    part: Part
    known_limit: KnownLimit | None = None


@dataclass(frozen=True)
class PublishedVersion:
    number: int
    fingerprint: str
    date: str  # ISO 8601
    questions: tuple[PublishedQuestion, ...]


@dataclass(frozen=True)
class Registry:
    """`versions.toml`: the published versions, by increasing number."""

    versions: tuple[PublishedVersion, ...] = ()

    def version(self, number: int) -> PublishedVersion | None:
        return next((v for v in self.versions if v.number == number), None)

    @property
    def latest(self) -> PublishedVersion | None:
        return self.versions[-1] if self.versions else None

    def retired(self, up_to: int) -> dict[str, int]:
        """{question id: the version that retired it}: present in a published version, absent from
        a later one (up to version `up_to`). Such an id is never reused (FR-6)."""
        retired: dict[str, int] = {}
        versions = [v for v in self.versions if v.number <= up_to]
        for previous, current in itertools.pairwise(versions):
            present = {q.id for q in current.questions}
            for question in previous.questions:
                if question.id not in present:
                    retired.setdefault(question.id, current.number)
        return retired


REGISTRY_HEADER: Final = (
    "# Registre des versions publiées du jeu d'évaluation (spec 005, FR-6).\n"
    "# Écrit par `uv run python -m tests.evaluations dataset publish`, jamais à la main : une "
    "version publiée\n# n'est jamais modifiée.\n\n"
)


def _published_question(entry: _Entry) -> PublishedQuestion | None:
    identifier = entry.text("id")
    fingerprint = entry.text("fingerprint")
    category = entry.closed("category", CATEGORIES)
    language = entry.closed("language", sorted(LANGUAGES))
    part = entry.closed("part", PARTS)
    known_limit = _known_limit(entry)
    if not entry.valid:
        return None
    assert identifier and fingerprint and category and language and part
    return PublishedQuestion(identifier, fingerprint, category, language, part, known_limit)


def load_registry(directory: Path = DATASET_DIR) -> Registry:
    """The registry of `directory` (empty when `versions.toml` is absent: nothing published)."""
    if not (directory / VERSIONS_FILE).is_file():
        return Registry()
    problems: list[str] = []
    data = _read(problems, directory, VERSIONS_FILE) or {}
    top = _Entry(problems, VERSIONS_FILE, data, ("versions",))
    versions = []
    for number, table in enumerate(top.tables("versions") or [], start=1):
        where = f"{VERSIONS_FILE} : version {table.get('number', f'n° {number}')}"
        entry = _Entry(problems, where, table, ("number", "fingerprint", "date", "questions"))
        version, fingerprint, day = (
            entry.integer("number"),
            entry.text("fingerprint"),
            entry.text("date"),
        )
        questions = []
        for index, item in enumerate(entry.tables("questions") or [], start=1):
            place = _identified(f"{where} : questions", "question", index, item)
            question = _published_question(_Entry(problems, place, item, _PUBLISHED_FIELDS))
            if question is not None:
                questions.append(question)
        if entry.valid and version is not None and fingerprint and day:
            versions.append(PublishedVersion(version, fingerprint, day, tuple(questions)))
    numbers = [v.number for v in versions]
    if numbers != sorted(set(numbers)):
        problems.append(f"{VERSIONS_FILE} : numéros de version en double ou dans le désordre")
    if problems:
        raise DatasetError(problems)
    return Registry(tuple(versions))


_PUBLISHED_FIELDS: Final = ("id", "fingerprint", "category", "language", "part", "known_limit")


def _registry_data(registry: Registry) -> dict[str, Any]:
    def question(q: PublishedQuestion) -> dict[str, Any]:
        entry = {k: v for k, v in asdict(q).items() if k != "known_limit"}
        if q.known_limit is not None:
            entry["known_limit"] = asdict(q.known_limit)
        return entry

    return {
        "versions": [
            {
                "number": v.number,
                "fingerprint": v.fingerprint,
                "date": v.date,
                "questions": [question(q) for q in v.questions],
            }
            for v in registry.versions
        ]
    }


def write_registry(directory: Path, registry: Registry) -> None:
    text = REGISTRY_HEADER + dumps_toml(_registry_data(registry))
    (directory / VERSIONS_FILE).write_text(text, encoding="utf-8", newline="\n")


def published_version(dataset: Dataset, fingerprint: str, today: str) -> PublishedVersion:
    """The registry entry of `dataset` published `today`."""
    return PublishedVersion(
        dataset.version,
        fingerprint,
        today,
        tuple(
            PublishedQuestion(
                q.id, question_fingerprint(q), q.category, q.language, q.part, q.known_limit
            )
            for q in dataset.questions
        ),
    )


@dataclass(frozen=True)
class VersionStatus:
    """Where the dataset stands against its registry: its version, fingerprint, whether it is
    published (and when), and what forbids it (FR-6)."""

    number: int
    fingerprint: str
    published: bool
    date: str | None
    problems: tuple[str, ...]

    def lines(self) -> list[str]:
        state = (
            f"publiée le {self.date}"
            if self.published
            else "non publiée (les niveaux 2 et 3 la refusent ; `dataset publish` la publie)"
        )
        lines = [f"Version {self.number} : {state}", f"Empreinte : {self.fingerprint}"]
        if self.problems:
            lines.append(f"Versions : {len(self.problems)} erreur(s) :")
            lines += [f"  - {problem}" for problem in self.problems]
        return lines


def version_status(
    dataset: Dataset, registry: Registry, *, sources: SourceRegistry = SOURCES
) -> VersionStatus:
    """FR-6, AC-6: a published version whose fingerprint changed fails (with the questions that
    changed); an id retired by a published version cannot come back; an unpublished version is
    newer than the last published one."""
    fingerprint = dataset_fingerprint(dataset, registry, sources=sources)
    number = dataset.version
    published = registry.version(number)
    problems = []
    if published is not None and published.fingerprint != fingerprint:
        before = {q.id: q.fingerprint for q in published.questions}
        now = {q.id: question_fingerprint(q) for q in dataset.questions}
        changed = sorted(i for i in before.keys() & now.keys() if before[i] != now[i])
        added, removed = sorted(now.keys() - before.keys()), sorted(before.keys() - now.keys())
        detail = "; ".join(
            text
            for text in (
                f"questions modifiées : {', '.join(changed)}" if changed else "",
                f"ajoutées : {', '.join(added)}" if added else "",
                f"retirées : {', '.join(removed)}" if removed else "",
            )
            if text
        )
        problems.append(
            f"version {number} publiée le {published.date} avec l'empreinte "
            f"{published.fingerprint}, mais le jeu a maintenant l'empreinte {fingerprint} : une "
            f"version publiée n'est jamais modifiée, changez de version (FR-6)"
            + (f" ({detail})" if detail else " (monde, injections, corpus ou texte source)")
        )
    latest = registry.latest
    if published is None and latest is not None and number < latest.number:
        problems.append(
            f"version {number} non publiée, antérieure à la dernière version publiée "
            f"({latest.number})"
        )
    retired = registry.retired(number)
    for question in dataset.questions:
        if question.id in retired:
            problems.append(
                f"{QUESTIONS_FILE} : {question.id} : identifiant retiré à la version "
                f"{retired[question.id]}, jamais réutilisé (FR-6)"
            )
    return VersionStatus(
        number,
        fingerprint,
        published is not None,
        published.date if published is not None else None,
        tuple(problems),
    )
