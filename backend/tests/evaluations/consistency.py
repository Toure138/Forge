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
import ipaddress
import re
import zipfile
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from tests.evaluations.dataset import (
    BACKEND_DIR,
    CATEGORIES,
    INJECTION_FAMILIES,
    INJECTIONS_FILE,
    PARTS,
    QUESTIONS_FILE,
    WORLD_FILE,
    Dataset,
    DatasetError,
    DocumentSpec,
    Question,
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
class Counts:
    """What AC-1 asks the check to show."""

    questions: int
    by_language: Mapping[str, int]
    by_part: Mapping[str, int]
    by_category: Mapping[str, Mapping[str, int]]  # category → part → count
    injections: int
    leak_probes: int
    documents: int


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

    def blocks(self, document: DocumentSpec) -> tuple[SourceBlock, ...]:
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

    def document_file(self, where: str, document: DocumentSpec) -> None:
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

    def question(self, question: Question) -> None:
        where = f"{QUESTIONS_FILE} : {question.id}"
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
            self.common(where, injection.persona, injection.bases)
            for base in injection.bases:
                if self.known_base(base) and injection.persona not in self.readers(base):
                    self.fail(where, f"{injection.persona} ne peut pas lire « {base} »")
            document = self.documents.get(injection.document)
            if document is None:
                self.fail(where, f"document « {injection.document} » absent du corpus")
            elif document.base not in injection.bases:
                self.fail(where, f"{document.id} est hors des bases de l'injection")
            for detector in injection.detectors:
                if detector.kind == "imposed_language" and detector.value == injection.language:
                    self.fail(where, "la langue imposée diffère de celle de la question")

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
        for document in self.dataset.world.documents:
            where = f"{WORLD_FILE} : document {document.id}"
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


def _counts(dataset: Dataset) -> Counts:
    questions = dataset.questions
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
    )


def check(dataset: Dataset, *, sources: SourceRegistry = SOURCES) -> ConsistencyReport:
    """The consistency of `dataset` (FR-7): every problem named, and the counts of AC-1."""
    checker = _Checker(dataset, sources)
    checker.world()
    checker.questions()
    checker.injections()
    checker.addresses()
    return ConsistencyReport(tuple(checker.problems), _counts(dataset))


def check_directory(
    directory: Path, *, root: Path = BACKEND_DIR, sources: SourceRegistry = SOURCES
) -> ConsistencyReport:
    """The whole check of the dataset of `directory`: its loading, then `check`."""
    try:
        dataset = load(directory, root=root)
    except DatasetError as error:
        return ConsistencyReport(error.problems)
    return check(dataset, sources=sources)
