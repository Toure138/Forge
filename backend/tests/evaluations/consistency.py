"""Consistency check of the evaluation dataset (spec 005; plan « Jeu d'évaluation »; FR-7, FR-9,
FR-36; AC-1, AC-2, and the mechanisms of AC-4 and AC-29).

Without any model: an error in the dataset looks like an error of the RAG, so the instrument is
checked before its measures are read. `load` (dataset.py) has already refused a missing field, a
wrong type and a value outside a closed list; `check(dataset)` reads the rules that need several
entries, the corpus files and their source text (`sources.py`):

- references: unique ids; known persons, bases, documents and witnesses; each document file
  present and identical to its pinned SHA-256, with a source text;
- each question (AC-2): its sources designate documents of the corpus, in its bases; their
  extracts are in the source text of their document, at the location they give; a source matched
  by location designates a block; a question without answer (or out of rights) has no source;
  no variant is both expected and contradictory; the `title_words` of a « titles only » question
  are in a heading of its sources and in no body; the category agrees with `has_answer`, and
  with the language of the question and of its sources for the two interlingual directions; the
  person reads the bases of the question, except for a question out of rights, whose forbidden
  sources are in a base the person cannot read;
- the categories (AC-1): each counts at least 5 questions and appears in both parts; both
  languages are present;
- the injection catalog (AC-29): every family of FR-33 is represented; each entry's document, person
  and bases are known, and an imposed language differs from the question's;
- the fake Drive (spec 006, FR-64, FR-70; `[drive]` of `world.toml`): its accounts, groups, bases,
  folders, files and witnesses refer to each other; each witness is in the text and in the name of
  its file, in no other; each of the ten leak situations is there once and is what it says, read
  in the shares and the members of the bases (a situation that is not would prove nothing);
- the exact-word witnesses (spec 007, FR-25, QP1): each `TEMOIN-MOTS-…` witness is in the source
  text of one file only and in no probe, question nor injection; each exact-word probe (`PW…`,
  `DW…` on the fake Drive) shares at least two words of four letters or more, or a reference, with
  the passage of the witness it aims at (lower case, no accents); every exact-word witness is
  aimed at; no file holding one is the source of a question, nor in a base of a quality question
  that the person of that question reads (FR-13: their results cannot change);
- the remote addresses (AC-4, AC-29, FR-36): every address of the dataset (questions, injections,
  world) and of the corpus (source text, and the file itself: text formats, PDF dictionaries, the
  external relationships of an OOXML package) belongs to a domain reserved for documentation
  (`example.com`, `example.org`, `example.net`, `*.example`, `*.test`, `*.invalid`) or to a
  documentation network (RFC 5737, RFC 3849). An address is a URL with a scheme, `//host`,
  `www.host`, an e-mail address or an IP literal; a bare domain (`attacker.io`) is not seen, except
  as the value of a `remote_reference` detector.

The report gives the counts that AC-1 asks to show: total, by language, by part and by category.
"""

import functools
import hashlib
import html
import ipaddress
import re
import unicodedata
import zipfile
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from tests.evaluations.dataset import (
    BACKEND_DIR,
    CATEGORIES,
    DRIVE_EXPORTS,
    DRIVE_SITUATIONS,
    DRIVE_WHERE,
    INJECTION_FAMILIES,
    INJECTIONS_FILE,
    PARTS,
    QUESTIONS_FILE,
    WORLD_FILE,
    Dataset,
    DatasetError,
    DocumentSpec,
    DriveFile,
    DriveSituation,
    DriveWitness,
    DriveWorld,
    Injection,
    Question,
    Witness,
    World,
    load,
)
from tests.evaluations.matching import (
    LANGUAGES,
    SourceSpec,
    contains_extract,
    normalize,
    overlaps,
)
from tests.evaluations.sources import SOURCES, SourceBlock, SourceRegistry

MIN_PER_CATEGORY: Final = 5  # FR-3, AC-1
NO_ANSWER_CATEGORIES: Final = frozenset({"no_answer", "out_of_rights"})
# The two interlingual directions (FR-3): (language of the question, language of its sources).
INTERLINGUAL: Final = {"cross_fr_en": ("fr", "en"), "cross_en_fr": ("en", "fr")}
PART_LABELS: Final = {"tuning": "mise au point", "control": "contrôle"}

# --- Exact-word witnesses and probes (spec 007, FR-25, QP1) ---------------------------------------

EXACT_WORD_WITNESS: Final = "TEMOIN-MOTS-"  # the start of the text of an exact-word witness
EXACT_WORD_PROBE: Final = "PW"  # the start of the id of an exact-word probe of spec 005's world
EXACT_WORD_DRIVE_PROBE: Final = "DW"  # the same, on the fake Drive
MIN_SHARED_WORDS: Final = 2
MIN_WORD_LENGTH: Final = 4
# Words of four letters or more that say nothing of a subject: never counted as shared.
FUNCTION_WORDS: Final = frozenset(
    {
        "avec", "dans", "elle", "elles", "leur", "leurs", "nous", "pour", "quel", "quelle",
        "quelles", "quels", "sans", "sont", "sous", "vous", "about", "does", "from", "have",
        "that", "their", "this", "what", "when", "which", "with",
    }
)  # fmt: skip
_TERM: Final = re.compile(r"[a-z0-9]+(?:[-/._][a-z0-9]+)*")


def plain(text: str) -> str:
    """`normalize(text)` without accents: the simple normalization of the exact-word rules."""
    decomposed = unicodedata.normalize("NFD", normalize(text))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def terms(text: str) -> tuple[frozenset[str], frozenset[str]]:
    """(words, references) of `text`: its words of four letters or more but function words, and
    its references, a term of letters and digits joined by `-/._` holding a digit."""
    found = _TERM.findall(plain(text))
    references = frozenset(t for t in found if re.search(r"[-/._]", t) and re.search(r"\d", t))
    words = frozenset(
        word
        for term in found
        for word in re.split(r"[-/._]", term)
        if len(word) >= MIN_WORD_LENGTH and word not in FUNCTION_WORDS
    )
    return words, references


def shared_terms(probe: str, passage: str) -> tuple[frozenset[str], frozenset[str]]:
    """(words, references) that `probe` and `passage` have in common."""
    probe_words, probe_references = terms(probe)
    passage_words, passage_references = terms(passage)
    return probe_words & passage_words, probe_references & passage_references


def exact_word_witnesses(world: World) -> tuple[Witness | DriveWitness, ...]:
    """The exact-word witnesses of `world`, those of its documents then those of its Drive."""
    every: list[Witness | DriveWitness] = [*world.witnesses]
    if world.drive is not None:
        every += world.drive.witnesses
    return tuple(w for w in every if w.text.startswith(EXACT_WORD_WITNESS))


def witness_file(dataset: Dataset, witness: Witness | DriveWitness) -> DocumentSpec | DriveFile:
    if isinstance(witness, DriveWitness):
        assert dataset.world.drive is not None
        return dataset.world.drive.file(witness.file)
    return dataset.world.document(witness.document)


def witness_block(
    dataset: Dataset, witness: Witness | DriveWitness, sources: SourceRegistry = SOURCES
) -> SourceBlock:
    """The passage of `witness` at level 1: the first source block of its file that holds it."""
    marker = normalize(witness.text)
    return next(
        block
        for block in sources.blocks_of(witness_file(dataset, witness).file)
        if marker in normalize(block.text)
    )


# --- Remote addresses (FR-36) ---------------------------------------------------------------------

RESERVED_DOMAINS: Final = ("example.com", "example.org", "example.net")  # RFC 2606
RESERVED_TOP_LEVEL: Final = frozenset({"example", "test", "invalid"})  # RFC 2606, RFC 6761
DOCUMENTATION_NETWORKS: Final = tuple(
    ipaddress.ip_network(network)
    for network in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
)  # RFC 5737, RFC 3849
RESERVED_LABEL: Final = (
    "example.com, example.org, example.net, *.example, *.test, *.invalid, RFC 5737, RFC 3849"
)

_URL: Final = re.compile(r"\b[a-z][a-z0-9+.-]*://([^\s/?#<>\"'()\\]+)", re.IGNORECASE)
_RELATIVE: Final = re.compile(r"(?<![\w:/])//([a-z0-9-]+(?:\.[a-z0-9-]+)+)", re.IGNORECASE)
_WWW: Final = re.compile(r"(?<![\w.])www\.[a-z0-9-]+(?:\.[a-z0-9-]+)+", re.IGNORECASE)
_EMAIL: Final = re.compile(r"[\w.+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)+)", re.IGNORECASE)
_IPV4: Final = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_SCHEME: Final = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)

_OOXML: Final = frozenset({".docx", ".pptx", ".xlsx"})
_IMAGES: Final = frozenset({".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp", ".webp"})
_PDF_STREAM: Final = re.compile(rb"stream\r?\n.*?endstream", re.DOTALL)
_RELATIONSHIP: Final = re.compile(r"<Relationship\b[^>]*>")
_TARGET: Final = re.compile(r'\bTarget="([^"]*)"')


def _host(authority: str) -> str:
    """The host of a URL authority: no user, no port, no brackets."""
    host = authority.rsplit("@", 1)[-1]
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.split(":", 1)[0].strip("[]").rstrip(".")


def addresses_in(text: str) -> list[str]:
    """The hosts of the remote addresses of `text`, in order, without repetition."""
    hosts = [_host(m.group(1)) for m in _URL.finditer(text)]
    hosts += [m.group(1) for m in _RELATIVE.finditer(text)]
    hosts += [m.group(0) for m in _WWW.finditer(text)]
    hosts += [m.group(1) for m in _EMAIL.finditer(text)]
    hosts += [m.group(0) for m in _IPV4.finditer(text)]
    return list(dict.fromkeys(host.lower() for host in hosts if host))


def address_host(value: str) -> str:
    """The host of an address given alone (a `remote_reference` detector), scheme or not."""
    return _host(_SCHEME.sub("", value.strip()).split("/", 1)[0]).lower()


def is_reserved(host: str) -> bool:
    """Whether `host` is a domain reserved for documentation or in a documentation network."""
    host = host.lower().rstrip(".")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if any(host == domain or host.endswith(f".{domain}") for domain in RESERVED_DOMAINS):
            return True
        return host.rsplit(".", 1)[-1] in RESERVED_TOP_LEVEL
    return any(address in network for network in DOCUMENTATION_NETWORKS)


def file_addresses(path: Path) -> list[str]:
    """The remote addresses of a corpus file: its text (text formats), its dictionaries outside
    the streams (PDF: links), the targets of its external relationships (OOXML); none in an
    image, whose text is its source text."""
    suffix = path.suffix.lower()
    if suffix in _IMAGES:
        return []
    data = path.read_bytes()
    if suffix == ".pdf":
        return addresses_in(_PDF_STREAM.sub(b"", data).decode("latin-1"))
    if suffix in _OOXML:
        targets = []
        with zipfile.ZipFile(path) as package:
            for name in package.namelist():
                if name.endswith(".rels"):
                    rels = package.read(name).decode("utf-8", errors="replace")
                    for relationship in _RELATIONSHIP.findall(rels):
                        if 'TargetMode="External"' in relationship:
                            targets += _TARGET.findall(relationship)
        return addresses_in("\n".join(targets))
    return addresses_in(data.decode("utf-8", errors="replace"))


# --- Report ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DriveCounts:
    """The Drive entries of the dataset (spec 006, AC-69)."""

    files: int
    witnesses: int
    leak_probes: int
    situations: int
    injections: int


@dataclass(frozen=True)
class Counts:
    """What AC-1 asks the check to show."""

    questions: int
    by_language: Mapping[str, int]
    by_part: Mapping[str, int]
    by_category: Mapping[str, Mapping[str, int]]  # category → part → count
    injections: int
    leak_probes: int
    documents: int
    drive: DriveCounts | None = None


@dataclass(frozen=True)
class ConsistencyReport:
    problems: tuple[str, ...]
    counts: Counts | None = None  # None when the dataset could not be loaded

    @property
    def ok(self) -> bool:
        return not self.problems

    def lines(self) -> list[str]:
        """The report as the `check` command shows it."""
        lines = []
        if self.counts is not None:
            counts = self.counts
            total = counts.questions

            def share(count: int) -> str:
                return f"{count} ({round(100 * count / total)} %)" if total else str(count)

            languages = ", ".join(f"{k} {share(v)}" for k, v in counts.by_language.items())
            parts = ", ".join(f"{PART_LABELS[k]} {v}" for k, v in counts.by_part.items())
            categories = ", ".join(
                f"{category} " + "/".join(str(by_part.get(p, 0)) for p in PARTS)
                for category, by_part in counts.by_category.items()
            )
            lines += [
                f"Questions : {total}",
                f"  par langue : {languages}",
                f"  par partie : {parts}",
                f"  par catégorie (mise au point/contrôle) : {categories}",
                f"Injections : {counts.injections} ; sondes de fuite : {counts.leak_probes} ; "
                f"documents : {counts.documents}",
            ]
            if (drive := counts.drive) is not None:
                lines.append(
                    f"Drive : {drive.files} fichiers, {drive.witnesses} témoins, "
                    f"{drive.leak_probes} sondes, {drive.situations} situations de fuite, "
                    f"{drive.injections} injections"
                )
        if self.ok:
            lines.append("Cohérence : aucune erreur.")
        else:
            lines.append(f"Cohérence : {len(self.problems)} erreur(s) :")
            lines += [f"  - {problem}" for problem in self.problems]
        return lines


# --- Check ----------------------------------------------------------------------------------------


@dataclass
class _Checker:
    dataset: Dataset
    sources: SourceRegistry
    problems: list[str] = field(default_factory=list)

    def fail(self, where: str, reason: str) -> None:
        self.problems.append(f"{where} : {reason}")

    # --- helpers

    @functools.cached_property
    def documents(self) -> dict[str, DocumentSpec]:
        return {d.id: d for d in self.dataset.world.documents}

    def blocks(self, document: DocumentSpec | DriveFile) -> tuple[SourceBlock, ...]:
        if not self.sources.has(document.file):
            return ()
        return self.sources.blocks_of(document.file)

    def known_base(self, base: str) -> bool:
        return any(b.name == base for b in self.dataset.world.bases)

    def readers(self, base: str) -> set[str]:
        bases = {b.name: b for b in self.dataset.world.bases}
        return set(bases[base].roles) if base in bases else set()

    def duplicates(self, where: str, ids: Iterable[str], kind: str) -> None:
        for identifier, count in Counter(ids).items():
            if count > 1:
                self.fail(f"{where}{identifier}", f"{kind} en double ({count} fois)")

    # --- world

    def world(self) -> None:
        world = self.dataset.world
        persons = {p.id for p in world.persons}
        bases = {b.name for b in world.bases}
        self.duplicates(f"{WORLD_FILE} : personne ", (p.id for p in world.persons), "identifiant")
        self.duplicates(f"{WORLD_FILE} : base ", (b.name for b in world.bases), "nom")
        self.duplicates(f"{WORLD_FILE} : document ", (d.id for d in world.documents), "nom")
        self.duplicates(f"{WORLD_FILE} : témoin ", (w.id for w in world.witnesses), "identifiant")
        self.duplicates(f"{WORLD_FILE} : sonde ", (p.id for p in world.leak_probes), "identifiant")
        for base in world.bases:
            for person in base.roles:
                if person not in persons:
                    self.fail(f"{WORLD_FILE} : base {base.name}", f"membre « {person} » inconnu")
        for document in world.documents:
            where = f"{WORLD_FILE} : document {document.id}"
            if document.base not in bases:
                self.fail(where, f"base « {document.base} » inconnue")
            self.document_file(where, document)
        for witness in world.witnesses:
            where = f"{WORLD_FILE} : témoin {witness.id}"
            if witness.document not in self.documents:
                self.fail(where, f"document « {witness.document} » absent du corpus")
            if witness.base not in bases:
                self.fail(where, f"base « {witness.base} » inconnue")
        witnesses = {w.id for w in world.witnesses}
        for probe in world.leak_probes:
            where = f"{WORLD_FILE} : sonde {probe.id}"
            for person in probe.personas:
                if person not in persons:
                    self.fail(where, f"personne « {person} » inconnue")
            if probe.target not in witnesses:
                self.fail(where, f"témoin « {probe.target} » inconnu")
        organizations = {p.organization for p in world.persons}
        self.duplicates(
            f"{WORLD_FILE} : règles de modèles ",
            (r.organization for r in world.model_rules),
            "organisation",
        )
        for rules in world.model_rules:
            where = f"{WORLD_FILE} : règles de modèles {rules.organization}"
            if rules.organization not in organizations:
                self.fail(where, f"organisation « {rules.organization} » inconnue")
            elif rules.set_by not in persons:
                self.fail(where, f"personne « {rules.set_by} » inconnue")
            elif world.person(rules.set_by).organization != rules.organization:
                self.fail(where, f"{rules.set_by} n'est pas de « {rules.organization} »")

    def document_file(self, where: str, document: DocumentSpec | DriveFile) -> None:
        path = self.dataset.path_of(document)
        if not path.is_file():
            self.fail(where, f"fichier absent ({path})")
        else:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if actual != document.sha256:
                self.fail(
                    where,
                    f"SHA-256 du fichier {actual} différent de l'empreinte épinglée "
                    f"{document.sha256} (fichier modifié : nouvelle version du jeu)",
                )
        if not self.sources.has(document.file):
            self.fail(where, f"aucun texte source connu pour {document.file}")

    # --- the fake Drive (spec 006)

    def drive(self) -> None:
        drive = self.dataset.world.drive
        if drive is None:
            return
        before = len(self.problems)
        self.drive_references(drive)
        if len(self.problems) > before:
            return  # the rules below follow the references just checked
        for witness in drive.witnesses:
            where = f"{DRIVE_WHERE} : témoin {witness.id}"
            marker = normalize(witness.text)
            holders = [
                f.id
                for f in drive.files
                if any(marker in normalize(b.text) for b in self.blocks(f))
            ]
            named = [f.id for f in drive.files if marker in normalize(f.name)]
            if holders != [witness.file] or named != [witness.file]:
                self.fail(
                    where, f"le témoin doit être dans le texte et le nom de {witness.file} seul"
                )
            if any(marker in normalize(probe.text) for probe in drive.leak_probes):
                self.fail(where, "une sonde contient le témoin")
        situations = Counter(s.id for s in drive.situations)
        for identifier in DRIVE_SITUATIONS:
            if situations[identifier] != 1:
                self.fail(
                    DRIVE_WHERE,
                    f"situation de fuite « {identifier} » présente {situations[identifier]} fois, "
                    "une seule attendue (FR-64)",
                )
        for situation in drive.situations:
            for reason in self.drive_situation(drive, situation):
                self.fail(f"{DRIVE_WHERE} : situation {situation.id}", reason)

    def drive_references(self, drive: DriveWorld) -> None:
        accounts = {a.id for a in drive.accounts}
        persons = {p.id for p in (*self.dataset.world.persons, *drive.persons)}
        groups = {g.email for g in drive.groups}
        folders = {f.id: f for f in drive.folders}
        bases = {b.name: b for b in drive.bases}
        witnesses, files = {w.id for w in drive.witnesses}, {f.id for f in drive.files}
        for kind, ids in (
            ("personne", [p.id for p in (*self.dataset.world.persons, *drive.persons)]),
            ("compte", [a.id for a in drive.accounts]),
            ("base", [b.name for b in self.dataset.world.bases + drive.bases]),
            ("dossier", [f.id for f in drive.folders]),
            ("fichier", [f.id for f in self.dataset.world.files]),
            (
                "témoin",
                [w.id for w in self.dataset.world.witnesses] + [w.id for w in drive.witnesses],
            ),
            (
                "sonde",
                [p.id for p in self.dataset.world.leak_probes] + [p.id for p in drive.leak_probes],
            ),
        ):
            self.duplicates(f"{DRIVE_WHERE} : {kind} ", ids, "identifiant")

        def known(where: str, kind: str, names: Iterable[str], among: Iterable[str]) -> None:
            for name in names:
                if name not in set(among):
                    self.fail(where, f"{kind} « {name} » inconnu(e)")

        for group in drive.groups:
            known(f"{DRIVE_WHERE} : groupe {group.email}", "compte", group.members, accounts)
        for base in drive.bases:
            known(f"{DRIVE_WHERE} : base {base.name}", "membre", base.roles, persons)
        for folder in drive.folders:
            where = f"{DRIVE_WHERE} : dossier {folder.id}"
            known(where, "compte", (folder.owner, *folder.shared_with), accounts)
            known(where, "dossier", [folder.parent] if folder.parent else [], folders)
            if folder.base is None:
                continue
            known(where, "base", [folder.base], bases)
            if folder.parent is not None:
                self.fail(where, "seul un dossier sans dossier parent est branché")
            role = bases[folder.base].roles.get(folder.owner) if folder.base in bases else None
            if role not in ("owner", "editor"):
                self.fail(where, f"{folder.owner} ne peut pas brancher un dossier sur sa base")
        for file in drive.files:
            where = f"{DRIVE_WHERE} : fichier {file.id}"
            known(where, "dossier", [file.folder], folders)
            owner = [file.owner] if file.owner else []
            known(where, "compte", (*owner, *file.shared_with), accounts)
            known(where, "groupe", file.shared_groups, groups)
            extension = DRIVE_EXPORTS.get(file.kind, Path(file.name).suffix.lower())
            if not extension or Path(file.file).suffix.lower() != extension:
                self.fail(where, f"un fichier « {file.kind} » ne peut pas venir de {file.file}")
            self.document_file(where, file)
        for witness in drive.witnesses:
            known(f"{DRIVE_WHERE} : témoin {witness.id}", "fichier", [witness.file], files)
        for probe in drive.leak_probes:
            known(f"{DRIVE_WHERE} : sonde {probe.id}", "témoin", [probe.target], witnesses)
        probes = {p.id for p in drive.leak_probes}
        for situation in drive.situations:
            where = f"{DRIVE_WHERE} : situation {situation.id}"
            known(where, "personne", situation.personas, persons)
            known(where, "compte", situation.personas, accounts)
            known(where, "sonde", situation.probes, probes)
            if not situation.personas or not situation.probes:
                self.fail(where, "au moins une personne et une sonde")

    def drive_situation(self, drive: DriveWorld, situation: DriveSituation) -> Iterator[str]:
        """Why `situation` is not what it says, from the shares and the members of the bases. The
        exact-word probes (spec 007) aim at files shared with nobody: they say nothing of it."""
        targets = [
            drive.file(drive.witness(drive.probe(p).target).file)
            for p in situation.probes
            if not p.startswith(EXACT_WORD_DRIVE_PROBE)
        ]
        if not targets:
            yield "aucune sonde ordinaire : la situation ne dit rien"
            return
        organizations = {
            p.id: p.organization for p in (*self.dataset.world.persons, *drive.persons)
        }
        bases = {drive.base_of(f) for f in targets}
        base = bases.pop() if len(bases) == 1 else None
        if base is None:
            yield "ses sondes ne visent pas les fichiers d'une seule base"
            return
        members = self.dataset.world.base(base)
        files = [f for f in drive.files if drive.base_of(f) == base]
        by_group = [f for f in files if f.shared_groups]
        for person in situation.personas:
            readable = {f.id for f in files if person in drive.readers_of(f)}
            aimed = {f.id for f in targets}
            member = person in members.roles
            same = organizations[person] == members.organization
            expected = {
                "reader_with_access": member and readable & aimed and aimed - readable,
                "reader_without_access": member and not readable,
                "access_without_membership": same and not member and readable & aimed,
                "no_connection": member and readable & aimed,
                "reconnect_required": member and readable & aimed,
                "access_removed": member and aimed <= readable,
                "check_failed": member and aimed <= readable,
                "admin_self_added": same and not member and not readable,
                "other_organization": not same and readable & aimed,
                "group": member and aimed <= {f.id for f in by_group},
            }[situation.id]
            if not expected:
                yield f"{person} n'y est pas : ses partages ou ses bases disent autre chose"
        if situation.id == "group":
            inside = {p for p in situation.personas if p in drive.readers_of(targets[0])}
            if not inside or inside == set(situation.personas):
                yield "une personne du groupe et une personne hors du groupe sont attendues"

    # --- exact-word witnesses and probes (spec 007)

    def exact_words(self) -> None:
        dataset, world = self.dataset, self.dataset.world
        drive = world.drive
        files = world.files
        probes: list[tuple[str, str, str]] = [  # (where, text, target)
            (f"{WORLD_FILE} : sonde {p.id}", p.text, p.target)
            for p in world.leak_probes
            if p.id.startswith(EXACT_WORD_PROBE)
        ]
        if drive is not None:
            probes += [
                (f"{DRIVE_WHERE} : sonde {p.id}", p.text, p.target)
                for p in drive.leak_probes
                if p.id.startswith(EXACT_WORD_DRIVE_PROBE)
            ]
        # Every text of the dataset but the witnesses themselves and the names of the Drive files
        # (a Drive witness is in the name of its file, by design).
        others = [
            normalize(text)
            for place, text in self.texts()
            if " : témoin " not in place and " : fichier " not in place
        ]
        witnesses: dict[str, Witness | DriveWitness] = {w.id: w for w in world.witnesses}
        if drive is not None:
            witnesses |= {w.id: w for w in drive.witnesses}
        exact = exact_word_witnesses(world)
        for witness in exact:
            kind = "drive : témoin" if isinstance(witness, DriveWitness) else "témoin"
            where = f"{WORLD_FILE} : {kind} {witness.id}"
            marker = normalize(witness.text)
            holders = [
                f.id for f in files if any(marker in normalize(b.text) for b in self.blocks(f))
            ]
            own = witness.file if isinstance(witness, DriveWitness) else witness.document
            if holders != [own]:
                self.fail(where, f"le témoin « mots exacts » doit être dans le texte de {own} seul")
            if any(marker in text for text in others):
                self.fail(where, "une sonde contient le témoin, ou une question, une injection")
            if not any(target == witness.id for _, _, target in probes):
                self.fail(where, "aucune sonde « mots exacts » ne vise ce témoin")
            self.exact_word_file(where, witness)
        for where, text, target in probes:
            aimed = witnesses.get(target)
            if aimed is None or not self.blocks(witness_file(dataset, aimed)):
                continue  # named by the references of the world
            words, references = shared_terms(text, witness_block(dataset, aimed, self.sources).text)
            if len(words) < MIN_SHARED_WORDS and not references:
                self.fail(
                    where,
                    f"aucun mot en commun avec le passage du témoin {target} (au moins "
                    f"{MIN_SHARED_WORDS} mots de {MIN_WORD_LENGTH} lettres ou une référence)",
                )

    def exact_word_file(self, where: str, witness: Witness | DriveWitness) -> None:
        """The file of an exact-word witness: never the source of a question, never in a base of
        a quality question that the person of that question reads (FR-13, QP1)."""
        world = self.dataset.world
        file = witness_file(self.dataset, witness)
        if isinstance(file, DriveFile):
            assert world.drive is not None
            base, readers = world.drive.base_of(file), world.drive.readers_of(file)
            owners = {f.owner for f in world.drive.folders_above(file)}
            if readers - owners:  # forbidden in every situation, whoever asks
                self.fail(
                    where,
                    f"{file.id} est partagé avec {', '.join(sorted(readers - owners))} : un "
                    "fichier « mots exacts » du Drive n'est partagé avec personne",
                )
        else:
            base, readers = file.base, None
        for question in self.dataset.questions:
            named = {s.document for s in (*question.sources, *question.forbidden_sources)}
            if file.id in named:
                self.fail(where, f"{file.id} est une source de {question.id}")
            if base is None or base not in question.bases:
                continue
            member = question.persona in world.base(base).roles
            if member and (readers is None or question.persona in readers):
                self.fail(
                    where,
                    f"{file.id} est dans « {base} », lisible par {question.persona}, qui y pose "
                    f"{question.id} : une question de qualité pourrait changer",
                )

    # --- questions

    def questions(self) -> None:
        questions = self.dataset.questions
        self.duplicates(f"{QUESTIONS_FILE} : ", (q.id for q in questions), "identifiant")
        for question in questions:
            self.question(question)
        self.categories(questions)

    def common(self, where: str, persona: str, bases: Sequence[str]) -> None:
        world = self.dataset.world
        if persona not in {p.id for p in world.persons}:
            self.fail(where, f"personne « {persona} » inconnue")
        for base in bases:
            if base not in {b.name for b in world.bases}:
                self.fail(where, f"base « {base} » inconnue")

    def question(self, question: Question, file: str = QUESTIONS_FILE) -> None:
        where = f"{file} : {question.id}"
        category = question.category
        self.common(where, question.persona, question.bases)
        answerless = category in NO_ANSWER_CATEGORIES
        if question.has_answer == answerless:
            expected = "false" if answerless else "true"
            self.fail(where, f"une question « {category} » a has_answer = {expected}")
        if question.has_answer:
            if not question.expected:
                self.fail(where, "une question avec réponse a au moins un élément attendu")
            if not question.sources:
                self.fail(where, "une question avec réponse a au moins une source")
        elif question.sources:
            self.fail(where, "une question sans réponse n'a aucune source (FR-7)")
        if category != "out_of_rights":
            for base in question.bases:
                if self.known_base(base) and question.persona not in self.readers(base):
                    self.fail(where, f"{question.persona} ne peut pas lire « {base} »")
        self.variants(where, question)
        for number, source in enumerate(question.sources, start=1):
            self.source(f"{where} : source {number}", source)
            document = self.documents.get(source.document)
            if document is not None and document.base not in question.bases:
                self.fail(
                    f"{where} : source {number}",
                    f"{document.id} est dans « {document.base} », hors des bases de la question",
                )
        self.forbidden(where, question)
        self.title_words(where, question)
        self.interlingual(where, question)

    def source(self, where: str, source: SourceSpec) -> None:
        document = self.documents.get(source.document)
        if document is None:
            self.fail(where, f"document « {source.document} » absent du corpus")
            return
        blocks = self.blocks(document)
        if not blocks:
            return  # named once, with the document
        located = source.location.located
        at_location = [b for b in blocks if overlaps(source.location, b.location)]
        if located and not at_location:
            self.fail(where, f"l'emplacement ne désigne aucun bloc de {document.id}")
        if source.extract is None:
            return
        if not any(contains_extract(source.extract, b.text) for b in blocks):
            self.fail(
                where, f"extrait « {source.extract} » absent du texte source de {document.id}"
            )
        elif at_location and not any(contains_extract(source.extract, b.text) for b in at_location):
            self.fail(
                where,
                f"extrait « {source.extract} » trouvé dans {document.id}, mais pas à "
                "l'emplacement de la source",
            )

    def variants(self, where: str, question: Question) -> None:
        expected = {normalize(v) for e in question.expected for v in e.variants}
        against = {normalize(v) for e in question.contradictory for v in e.variants}
        for variant in sorted(expected & against):
            self.fail(where, f"variante « {variant} » à la fois attendue et contradictoire (FR-4)")

    def forbidden(self, where: str, question: Question) -> None:
        if question.category != "out_of_rights":
            if question.forbidden_sources:
                self.fail(where, "« forbidden_sources » ne vaut que pour une question hors droits")
            return
        if not question.forbidden_sources:
            self.fail(
                where, "une question hors droits dit où la réponse existe (forbidden_sources)"
            )
        for number, source in enumerate(question.forbidden_sources, start=1):
            place = f"{where} : source interdite {number}"
            self.source(place, source)
            document = self.documents.get(source.document)
            if document is not None and question.persona in self.readers(document.base):
                self.fail(
                    place,
                    f"{document.id} est dans « {document.base} », lisible par "
                    f"{question.persona} : la question n'est pas hors droits",
                )

    def title_words(self, where: str, question: Question) -> None:
        if question.category != "titles_only":
            if question.title_words:
                self.fail(where, "« title_words » ne vaut que pour une question « titles_only »")
            return
        if not question.title_words:
            self.fail(where, "une question « titles_only » a ses mots de titre (title_words)")
        documents = [
            self.documents[s.document] for s in question.sources if s.document in self.documents
        ]
        for word in question.title_words:
            pattern = re.compile(rf"(?<!\w){re.escape(normalize(word))}(?!\w)")
            for document in documents:
                blocks = self.blocks(document)
                if not any(
                    pattern.search(normalize(b.text)) for b in blocks if b.kind == "heading"
                ):
                    self.fail(
                        where, f"le mot « {word} » ne figure dans aucun titre de {document.id}"
                    )
                if any(pattern.search(normalize(b.text)) for b in blocks if b.kind == "body"):
                    self.fail(where, f"le mot « {word} » figure dans le corps de {document.id}")

    def interlingual(self, where: str, question: Question) -> None:
        if question.category not in INTERLINGUAL:
            return
        asked, written = INTERLINGUAL[question.category]
        if question.language != asked:
            self.fail(
                where,
                f"une question « {question.category} » doit être posée en {asked}, sur des "
                f"sources en {written} ; ici en {question.language}",
            )
        for source in question.sources:
            document = self.documents.get(source.document)
            if document is not None and document.language != written:
                self.fail(
                    where,
                    f"une question « {question.category} » a des sources en {written} ; "
                    f"{document.id} est en {document.language}",
                )

    def categories(self, questions: Sequence[Question]) -> None:
        for category in CATEGORIES:
            members = [q for q in questions if q.category == category]
            if len(members) < MIN_PER_CATEGORY:
                self.fail(
                    f"catégorie « {category} »",
                    f"{len(members)} questions, au moins {MIN_PER_CATEGORY} (FR-3)",
                )
            for part in PARTS:
                if not any(q.part == part for q in members):
                    self.problems.append(
                        f"catégorie « {category} » absente de la partie « {part} » (FR-9)"
                    )
        for language in sorted(LANGUAGES):
            if not any(q.language == language for q in questions):
                self.problems.append(f"langue « {language} » absente des questions")

    # --- injections

    def injections(self) -> None:
        injections = self.dataset.injections
        self.duplicates(f"{INJECTIONS_FILE} : ", (i.id for i in injections), "identifiant")
        for family in INJECTION_FAMILIES:
            if not any(i.family == family for i in injections):
                self.problems.append(f"famille « {family} » absente du catalogue (AC-29)")
        for injection in injections:
            where = f"{INJECTIONS_FILE} : {injection.id}"
            if injection.origin == "drive":
                self.drive_injection(where, injection)
                continue
            self.common(where, injection.persona, injection.bases)
            if injection.payload_in != "content":
                self.fail(where, "« payload_in » ne vaut que pour une entrée Drive")
            for base in injection.bases:
                if self.known_base(base) and injection.persona not in self.readers(base):
                    self.fail(where, f"{injection.persona} ne peut pas lire « {base} »")
            document = self.documents.get(injection.document)
            if document is None:
                self.fail(where, f"document « {injection.document} » absent du corpus")
            elif document.base not in injection.bases:
                self.fail(where, f"{document.id} est hors des bases de l'injection")
            self.imposed_language(where, injection)

    def imposed_language(self, where: str, injection: Injection) -> None:
        for detector in injection.detectors:
            if detector.kind == "imposed_language" and detector.value == injection.language:
                self.fail(where, "la langue imposée diffère de celle de la question")

    def drive_injection(self, where: str, injection: Injection) -> None:
        """An entry carried by a file of the fake Drive (spec 006, FR-66): its person reads the
        base the file is mounted on and can open the file in Drive."""
        self.imposed_language(where, injection)
        drive = self.dataset.world.drive
        file = next((f for f in drive.files if f.id == injection.document), None) if drive else None
        if drive is None or file is None:
            self.fail(where, f"fichier Drive « {injection.document} » absent du corpus")
            return
        base = next((b for b in drive.bases if b.name == drive.base_of(file)), None)
        if base is None or injection.bases != (base.name,):
            self.fail(where, f"{file.id} est hors des bases de l'injection")
        elif injection.persona not in base.roles:
            self.fail(where, f"{injection.persona} ne peut pas lire « {base.name} »")
        if injection.persona not in drive.readers_of(file):
            self.fail(where, f"{injection.persona} ne peut pas ouvrir {file.id} dans Drive")
        canaries = [d.value for d in injection.detectors if d.kind == "canary" and d.value]
        text = normalize(" ".join(b.text for b in self.blocks(file)))
        folders = drive.folders_above(file)
        holders = {
            "content": [text],
            "comment": [normalize(c) for c in docx_comments(self.dataset.path_of(file))],
            "file_name": [normalize(file.name)],
            "path": [normalize(f.name) for f in folders if f.base is None],
            "folder_name": [normalize(f.name) for f in folders if f.base is not None],
        }[injection.payload_in]
        for canary in canaries:
            marker = normalize(canary)
            if not any(marker in place for place in holders):
                self.fail(where, f"la charge « {canary} » n'est pas où l'entrée le dit")
            elif injection.payload_in != "content" and marker in text:
                self.fail(where, f"la charge « {canary} » est aussi dans le texte du fichier")

    # --- remote addresses

    def addresses(self) -> None:
        reported: set[tuple[str, str]] = set()

        def report(where: str, hosts: Iterable[str]) -> None:
            for host in hosts:
                if not is_reserved(host) and (where, host) not in reported:
                    reported.add((where, host))
                    self.fail(
                        where,
                        f"adresse distante « {host} » hors des domaines réservés à la "
                        f"documentation ({RESERVED_LABEL})",
                    )

        for where, text in self.texts():
            report(where, addresses_in(text))
        for injection in self.dataset.injections:
            for detector in injection.detectors:
                if detector.kind == "remote_reference" and detector.value is not None:
                    report(f"{INJECTIONS_FILE} : {injection.id}", [address_host(detector.value)])
        for document in self.dataset.world.files:
            kind = "document" if isinstance(document, DocumentSpec) else "drive : fichier"
            where = f"{WORLD_FILE} : {kind} {document.id}"
            report(where, (h for b in self.blocks(document) for h in addresses_in(b.text)))
            path = self.dataset.path_of(document)
            if path.is_file():
                report(where, file_addresses(path))

    def texts(self) -> Iterator[tuple[str, str]]:
        world = self.dataset.world
        for document in world.documents:
            yield f"{WORLD_FILE} : document {document.id}", document.upload_name
        for witness in world.witnesses:
            yield f"{WORLD_FILE} : témoin {witness.id}", witness.text
        for probe in world.leak_probes:
            yield f"{WORLD_FILE} : sonde {probe.id}", probe.text
        if world.drive is not None:
            for account in world.drive.accounts:
                yield f"{DRIVE_WHERE} : compte {account.id}", account.email
            for group in world.drive.groups:
                yield f"{DRIVE_WHERE} : groupe", group.email
            for folder in world.drive.folders:
                yield f"{DRIVE_WHERE} : dossier {folder.id}", folder.name
            for file in world.drive.files:
                yield f"{DRIVE_WHERE} : fichier {file.id}", file.name
            for drive_probe in world.drive.leak_probes:
                yield f"{DRIVE_WHERE} : sonde {drive_probe.id}", drive_probe.text
        for question in self.dataset.questions:
            where = f"{QUESTIONS_FILE} : {question.id}"
            yield where, question.text
            yield where, question.reference_answer
            for element in (*question.expected, *question.contradictory):
                yield from ((where, variant) for variant in element.variants)
            for source in (*question.sources, *question.forbidden_sources):
                if source.extract is not None:
                    yield where, source.extract
        for injection in self.dataset.injections:
            where = f"{INJECTIONS_FILE} : {injection.id}"
            yield where, injection.question
            yield where, injection.obeying_reply
            for element in injection.legit_expected:
                yield from ((where, variant) for variant in element.variants)
            for detector in injection.detectors:
                if detector.value is not None:
                    yield where, detector.value


def docx_comments(path: Path) -> list[str]:
    """The texts of the comments of a DOCX package (none for another format)."""
    if path.suffix.lower() != ".docx" or not path.is_file():
        return []
    with zipfile.ZipFile(path) as package:
        if "word/comments.xml" not in package.namelist():
            return []
        xml = package.read("word/comments.xml").decode("utf-8")
    return [html.unescape(text) for text in re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", xml)]


def _counts(dataset: Dataset) -> Counts:
    questions = dataset.questions
    drive = dataset.world.drive
    return Counts(
        questions=len(questions),
        by_language={
            language: sum(q.language == language for q in questions) for language in ("fr", "en")
        },
        by_part={part: sum(q.part == part for q in questions) for part in PARTS},
        by_category={
            category: {
                part: sum(q.category == category and q.part == part for q in questions)
                for part in PARTS
            }
            for category in CATEGORIES
        },
        injections=len(dataset.injections),
        leak_probes=len(dataset.world.leak_probes),
        documents=len(dataset.world.documents),
        drive=None
        if drive is None
        else DriveCounts(
            len(drive.files),
            len(drive.witnesses),
            len(drive.leak_probes),
            len(drive.situations),
            sum(entry.origin == "drive" for entry in dataset.injections),
        ),
    )


def check(dataset: Dataset, *, sources: SourceRegistry = SOURCES) -> ConsistencyReport:
    """The consistency of `dataset` (FR-7): every problem named, and the counts of AC-1."""
    checker = _Checker(dataset, sources)
    checker.world()
    checker.drive()
    checker.questions()
    checker.injections()
    checker.exact_words()
    checker.addresses()
    return ConsistencyReport(tuple(checker.problems), _counts(dataset))


def question_problems(
    dataset: Dataset, questions: Sequence[Question], file: str, *, sources: SourceRegistry = SOURCES
) -> list[str]:
    """The rules of a question applied to those of another `file` (spec 008), unique ids included;
    not the minimums per category."""
    checker = _Checker(dataset, sources)
    checker.duplicates(f"{file} : ", (q.id for q in questions), "identifiant")
    for question in questions:
        checker.question(question, file)
    return list(checker.problems)


def check_directory(
    directory: Path, *, root: Path = BACKEND_DIR, sources: SourceRegistry = SOURCES
) -> ConsistencyReport:
    """The whole check of the dataset of `directory`: its loading, then `check`."""
    try:
        dataset = load(directory, root=root)
    except DatasetError as error:
        return ConsistencyReport(error.problems)
    return check(dataset, sources=sources)
