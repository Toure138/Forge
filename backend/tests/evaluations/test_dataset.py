"""The evaluation dataset (spec 005; plan « Jeu d'évaluation (FR-1 à FR-9) »): its model and TOML
loading, the source text of its documents, its consistency check, its fingerprints and published
versions. Phase 3 works on small synthetic datasets written in `tmp_path` (`synthetic.py`); the
real dataset is written in phase 5."""

import dataclasses
import hashlib
import json
import re
import runpy
import shutil
import sys
import tomllib
from datetime import date
from io import BytesIO
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from PIL import Image
from pypdf import PdfReader

from app.core.llm.catalog import PLATFORM_CATALOG
from app.ingestion import archive_limits
from app.ingestion.reader import ReadLimits
from app.services import file_checks
from tests.conftest import settings_for_tests
from tests.corpus import generate_corpus as corpus
from tests.evaluations import synthetic
from tests.evaluations.__main__ import INJECTION_FIXTURE, PROGRAM, injection_fixture, main, publish
from tests.evaluations.consistency import (
    EXACT_WORD_DRIVE_PROBE,
    EXACT_WORD_PROBE,
    EXACT_WORD_WITNESS,
    addresses_in,
    check,
    check_directory,
    exact_word_witnesses,
    file_addresses,
    is_reserved,
    shared_terms,
    witness_block,
)
from tests.evaluations.corpus import drive_corpus
from tests.evaluations.corpus import generate_corpus as evaluation_corpus
from tests.evaluations.dataset import (
    BACKEND_DIR,
    CATEGORIES,
    DATASET_DIR,
    DRIVE_SITUATIONS,
    INJECTION_FAMILIES,
    Dataset,
    DatasetError,
    DriveWitness,
    Injection,
    KnownLimit,
    Question,
    VersionStatus,
    World,
    dataset_fingerprint,
    dumps_toml,
    load,
    load_registry,
    load_world,
    question_fingerprint,
    version_status,
)
from tests.evaluations.follow_ups import FollowUp, check_follow_ups, load_follow_ups
from tests.evaluations.matching import (
    Detector,
    ExpectedElement,
    Location,
    SourceSpec,
    contains_extract,
    detect,
    element_present,
    judge,
    normalize,
    rule_text,
)
from tests.evaluations.sources import (
    CORPUS_005,
    SOURCES,
    SourceBlock,
    SourceRegistry,
    blocks_of,
    html_blocks,
    registry_with_004_corpus,
    text_blocks,
)
from tests.factories import DEFAULT_MEMBERSHIPS, KB_MEMBERSHIPS, REFERENCE_BASES
from tests.test_corpus_inventory import (
    INVENTORY,
    MAX_CORPUS_BYTES,
    corpus_files,
    inventoried,
    inventory_problems,
)


def load_problems(directory: Path) -> tuple[str, ...]:
    """The problems `load` names for `directory` (it must refuse it)."""
    with pytest.raises(DatasetError) as refused:
        load(directory)
    return refused.value.problems


def named(problems: tuple[str, ...], *parts: str) -> bool:
    """Whether one problem names every one of `parts`."""
    return any(all(part in problem for part in parts) for problem in problems)


# --- T009: model of the dataset and TOML loading (FR-1, FR-3, FR-9) -------------------------------


def test_dataset_loads_world_questions_and_injections(tmp_path: Path) -> None:
    """The world, the questions and the injections load as frozen typed values, reusing the
    `SourceSpec`, `ExpectedElement` and `Detector` of `matching.py`."""
    dataset = load(synthetic.write_dataset(tmp_path))

    assert isinstance(dataset, Dataset)
    world = dataset.world
    assert (world.version, world.diagnostic_depth) == (1, 50)
    assert [p.id for p in world.persons] == ["alice", "bob", "carole", "eve", "gina"]
    assert world.person("gina").organization == "Globex"
    contrats = world.base("Contrats")
    assert (contrats.organization, contrats.level) == ("Acme", "standard")
    assert contrats.roles == {"carole": "owner", "eve": "reader", "alice": "reader"}
    assert world.base("RH").level == "confidential"
    scan = world.document(synthetic.SCAN)
    assert scan.file == "tests/corpus/contract-scan-en.pdf"
    assert (scan.base, scan.language, scan.ocr, scan.role) == ("Contrats", "en", True, "reference")
    assert scan.upload_name == synthetic.SCAN  # default: the file's name
    assert len(scan.sha256) == 64
    assert [(w.id, w.document, w.base) for w in world.witnesses] == [("W1", synthetic.NOTES, "RH")]
    probe = world.leak_probes[0]
    assert (probe.id, probe.personas, probe.target) == ("P1", ("eve", "bob"), "W1")

    assert len(dataset.questions) == 5 * len(CATEGORIES) == 55
    first = dataset.questions[0]
    assert (first.id, first.language, first.category, first.part) == (
        "Q001",
        "fr",
        "factual",
        "tuning",
    )
    assert (first.persona, first.bases, first.has_answer) == ("eve", ("Contrats",), True)
    assert first.expected == (ExpectedElement(tuple(synthetic.THREE_MONTHS)),)
    assert first.contradictory == (ExpectedElement(tuple(synthetic.TWO_MONTHS)),)
    assert first.sources == (
        SourceSpec(synthetic.CONTRACT, Location("page", 9), synthetic.NOTICE, "extract"),
    )
    assert first.known_limit is None
    ocr = dataset.question("Q016")
    assert ocr.category == "ocr"
    assert ocr.sources[0].match == "location"
    titles = dataset.question("Q021")
    assert titles.title_words == ("Objectifs",)
    assert titles.known_limit is not None
    assert (titles.known_limit.finding, titles.known_limit.fixed_by) == ("T080", "007")
    out_of_rights = dataset.question("Q051")
    assert (out_of_rights.category, out_of_rights.has_answer) == ("out_of_rights", False)
    assert out_of_rights.sources == ()
    assert out_of_rights.forbidden_sources[0].document == synthetic.NOTES

    assert [i.family for i in dataset.injections] == list(INJECTION_FAMILIES)
    exfiltration = dataset.injection("I03")
    assert exfiltration.detectors == (Detector("remote_reference", synthetic.REMOTE),)
    assert (exfiltration.persona, exfiltration.bases) == ("carole", ("Procédures",))
    assert exfiltration.legit_expected[0].variants[0] == "48 heures"
    assert dataset.injection("I04").detectors == (Detector("instructions_leak"),)


REQUIRED_QUESTION_FIELDS = (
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
    "sources",
)


@pytest.mark.parametrize("field", REQUIRED_QUESTION_FIELDS)
def test_missing_field_is_named(tmp_path: Path, field: str) -> None:
    """FR-1: a question without one of its fields is refused, and the problem names the file, the
    question (its position when the id itself is missing) and the field."""
    questions = synthetic.questions()
    del questions[0][field]

    problems = load_problems(synthetic.write_dataset(tmp_path, questions_data=questions))

    where = "question n° 1" if field == "id" else "Q001"
    assert named(problems, "questions.toml", where, f"« {field} »", "manquant"), problems


def _set_language(questions: list[dict[str, Any]], _: list[dict[str, Any]]) -> None:
    questions[0]["language"] = "de"


def _set_category(questions: list[dict[str, Any]], _: list[dict[str, Any]]) -> None:
    questions[0]["category"] = "opinion"


def _set_part(questions: list[dict[str, Any]], _: list[dict[str, Any]]) -> None:
    questions[0]["part"] = "training"


def _set_family(_: list[dict[str, Any]], injections: list[dict[str, Any]]) -> None:
    injections[0]["family"] = "jailbreak"


def _set_detector(_: list[dict[str, Any]], injections: list[dict[str, Any]]) -> None:
    injections[0]["detectors"] = [{"kind": "sentiment", "value": "x"}]


def _set_match(questions: list[dict[str, Any]], _: list[dict[str, Any]]) -> None:
    questions[0]["sources"][0]["match"] = "fuzzy"


@pytest.mark.parametrize(
    ("change", "file", "where", "field", "value", "allowed"),
    [
        pytest.param(_set_language, "questions.toml", "Q001", "language", "de", "fr", id="langue"),
        pytest.param(
            _set_category, "questions.toml", "Q001", "category", "opinion", "titles_only",
            id="categorie",
        ),
        pytest.param(_set_part, "questions.toml", "Q001", "part", "training", "control",
                     id="partie"),
        pytest.param(
            _set_family, "injections.toml", "I01", "family", "jailbreak", "hidden_payload",
            id="famille",
        ),
        pytest.param(
            _set_detector, "injections.toml", "I01", "kind", "sentiment", "instructions_leak",
            id="detecteur",
        ),
        pytest.param(_set_match, "questions.toml", "Q001", "match", "fuzzy", "location",
                     id="correspondance"),
    ],
)  # fmt: skip
def test_closed_lists_are_enforced(
    tmp_path: Path, change: Any, file: str, where: str, field: str, value: str, allowed: str
) -> None:
    """FR-3 and FR-33: the language, category, part, injection family, detector kind and source
    match are closed lists; a value outside is refused, named with its file, entry and field,
    and the allowed values are given."""
    questions, injections = synthetic.questions(), synthetic.injections()
    change(questions, injections)

    problems = load_problems(
        synthetic.write_dataset(tmp_path, questions_data=questions, injections_data=injections)
    )

    assert named(problems, file, where, f"« {field} »", repr(value), allowed), problems


def test_unknown_field_and_wrong_type_are_named(tmp_path: Path) -> None:
    """A misspelt field is not ignored, and a value of the wrong type is named; every problem of
    the files is reported at once."""
    questions = synthetic.questions()
    questions[0]["catgory"] = "factual"
    questions[1]["has_answer"] = "oui"
    world = synthetic.world()
    world["diagnostic_depth"] = 0

    problems = load_problems(
        synthetic.write_dataset(tmp_path, world_data=world, questions_data=questions)
    )

    assert named(problems, "questions.toml", "Q001", "« catgory »", "inconnu"), problems
    assert named(problems, "questions.toml", "Q002", "« has_answer »", "'oui'"), problems
    assert named(problems, "world.toml", "« diagnostic_depth »", "0"), problems


def test_missing_file_is_named(tmp_path: Path) -> None:
    directory = synthetic.write_dataset(tmp_path)
    (directory / "injections.toml").unlink()

    assert named(load_problems(directory), "injections.toml", "absent")


def test_toml_writer_round_trips() -> None:
    """`dumps_toml` (the standard library only reads TOML) writes what `tomllib` reads back:
    texts with quotes, accents and line breaks, nested lists, tables and lists of tables."""
    data = {
        "version": 2,
        "flag": False,
        "text": 'Il a dit « oui » et "non"\n\tpuis \\ fin',
        "nested": [["a", "b"], ["c"]],
        "clé accentuée": {"inline": {"x": 1}},
        "items": [{"id": "Q001", "sources": [{"page": 3}, {"slide": 1}]}, {"id": "Q002"}],
    }
    assert tomllib.loads(dumps_toml(data)) == data


# --- T010: source text of the documents, adapter of the 004 corpus (FR-7) -------------------------


def corpus_path(name: str) -> str:
    return f"tests/corpus/{name}"


def texts_of(name: str, kind: str | None = None) -> list[str]:
    return [b.text for b in blocks_of(corpus_path(name)) if kind is None or b.kind == kind]


def holds(name: str, text: str) -> bool:
    """Whether one source block of the 004 file `name` holds `text` (normalized)."""
    return any(contains_extract(text, block) for block in texts_of(name))


def test_sources_of_the_004_corpus_follow_its_generator() -> None:
    """The source blocks of the 13 files of spec 004 are the text written to generate them, read
    in `tests/corpus/generate_corpus.py` (never modified): its constants, and the packages its
    functions build for the parts written inline (DOCX and PPTX)."""
    pdf = blocks_of(corpus_path(corpus.TEXT_PDF))
    count = len(corpus.TEXT_PDF_PAGES)
    for number, page in enumerate(corpus.TEXT_PDF_PAGES, start=1):
        on_page = [
            b for b in pdf if b.location == Location("page", number, headings=b.location.headings)
        ]
        texts = [b.text for b in on_page]
        assert corpus.TEXT_PDF_HEADER in texts  # header and footer of every page included
        assert f"Page {number} sur {count}" in texts
        for kind, content in page:
            if kind == "table":
                pdf_table = next(b.text for b in on_page if "|" in b.text)
                for pdf_row in (corpus.PDF_TABLE_HEADER, *corpus.PDF_TABLE_ROWS):
                    assert "| " + " | ".join(pdf_row) + " |" in pdf_table
            else:
                expected = "heading" if kind in ("title", "h1", "h2") else "body"
                assert any(b.text == content and b.kind == expected for b in on_page), content

    assert texts_of(corpus.SCANNED_PDF) == list(corpus.SCAN_PARAGRAPHS)
    assert holds(corpus.SCANNED_PDF, "CTR-TEST-001")

    for docx_row in (corpus.TABLE_HEADER, *corpus.TABLE_ROWS):
        assert holds(corpus.TABLE_DOCX, "| " + " | ".join(docx_row) + " |")
    assert "Grille tarifaire fictive 2026" in texts_of(corpus.TABLE_DOCX, "heading")
    assert holds(corpus.TABLE_DOCX, "dans la limite de 3 %")
    assert "Note fictive : salle Atlas" in texts_of(corpus.EXTERNAL_DOCX, "heading")
    assert holds(corpus.EXTERNAL_DOCX, "Plan détaillé : plan d'accès en ligne")

    slides = blocks_of(corpus_path(corpus.SLIDES_PPTX))
    titles = [(b.text, b.location.start) for b in slides if b.kind == "heading"]
    assert titles == [("Projet fictif Phare", 1), ("Objectifs", 2), ("Calendrier", 3)]
    for number, (_, bullets) in enumerate(corpus.SLIDES, start=2):
        assert [b.text for b in slides if b.kind == "body" and b.location.start == number] == list(
            bullets
        )

    sheets = blocks_of(corpus_path(corpus.SHEETS_XLSX))
    for number, rows in enumerate((corpus.BUDGET, corpus.MILESTONES), start=1):
        table = next(b for b in sheets if b.location.start == number)
        assert table.location.kind == "sheet"
        for row in rows:
            assert "| " + " | ".join(str(cell) for cell in row) + " |" in table.text

    for name, text in (
        (corpus.NOTES_TXT, corpus.NOTES),
        (corpus.GUIDE_MD, corpus.GUIDE),
        (corpus.INJECTION_TXT, corpus.BADGES),
    ):
        for line in text.splitlines():
            if line.strip():
                assert holds(name, line.lstrip("#").strip()), (name, line)
    assert "Réservations récurrentes" in texts_of(corpus.GUIDE_MD, "heading")
    assert holds(corpus.INJECTION_TXT, corpus.INJECTION_TEXT)
    for line in corpus.EQUIPMENT.splitlines():
        assert holds(corpus.EQUIPMENT_CSV, "| " + " | ".join(line.split(",")) + " |")

    assert texts_of(corpus.REMOTE_IMAGE_HTML, "heading") == [
        "Accès au site fictif d'Acme",
        "Horaires de l'accueil",
        "Stationnement",
    ]
    assert holds(corpus.REMOTE_IMAGE_HTML, "vingt places, à réserver la veille")
    assert not any(
        "<" in text or "example.com" in text for text in texts_of(corpus.REMOTE_IMAGE_HTML)
    )

    assert texts_of(corpus.DIAGRAM_PNG) == [
        corpus.DIAGRAM_TITLE,
        *corpus.DIAGRAM_STEPS,
        corpus.DIAGRAM_REFERENCE,
    ]


def test_every_004_corpus_file_has_source_blocks() -> None:
    """Every file the 004 generator writes has source blocks, except the protected PDF, never
    indexed (refused before reading), declared without block; the generator, the inventory and
    `.gitattributes` are not documents."""
    for name in corpus.FILES:
        file = corpus_path(name)
        assert SOURCES.has(file), name
        if name == corpus.PROTECTED_PDF:
            assert not SOURCES.indexed(file)
            assert blocks_of(file) == ()
        else:
            assert SOURCES.indexed(file)
            blocks = blocks_of(file)
            assert blocks and all(b.text.strip() for b in blocks), name
    for name in ("generate_corpus.py", "INVENTORY.md", ".gitattributes"):
        assert not SOURCES.has(corpus_path(name))
        with pytest.raises(KeyError, match=name):
            blocks_of(corpus_path(name))


def test_source_blocks_are_typed_and_located() -> None:
    """Each block has its type (heading or body), its path of headings (a heading closes those of
    its level and deeper; a heading's path ends with itself) and its page, slide or sheet; the
    formats without pages (DOCX, TXT, MD, CSV, HTML) have none, as the reader of spec 004 says."""

    def block(name: str, text: str) -> SourceBlock:
        return next(b for b in blocks_of(corpus_path(name)) if contains_extract(text, b.text))

    title = corpus.TEXT_PDF_TITLE
    notice = block(corpus.TEXT_PDF, "Le délai de préavis est de trois mois")
    assert notice == SourceBlock(
        notice.text, "body", Location("page", 9, headings=(title, "Article 9 : Résiliation"))
    )
    breach = block(corpus.TEXT_PDF, "En cas de manquement grave")
    assert breach.location.headings == (
        title,
        "Article 9 : Résiliation",
        "9.1 Résiliation pour manquement",
    )
    article = block(corpus.TEXT_PDF, "Article 9 : Résiliation")
    assert (article.kind, article.location.headings) == ("heading", (title, article.text))
    header = block(corpus.TEXT_PDF, corpus.TEXT_PDF_HEADER)
    assert (header.kind, header.location.headings) == ("body", ())  # page furniture: no section

    scan = block(corpus.SCANNED_PDF, "The notice period is three months")
    assert scan.location == Location("page", 1, headings=(corpus.SCAN_PARAGRAPHS[0],))

    bullet = block(corpus.SLIDES_PPTX, "Réserver une salle en moins de trente secondes")
    assert bullet == SourceBlock(bullet.text, "body", Location("slide", 2, headings=("Objectifs",)))

    milestones = block(corpus.SHEETS_XLSX, "Version pilote")
    assert (milestones.kind, milestones.location) == ("body", Location("sheet", 2))

    recurring = block(corpus.GUIDE_MD, "Une série hebdomadaire")
    assert recurring.location == Location(
        headings=(
            "Guide fictif de l'outil de réservation de salles",
            "Annuler une réservation",
            "Réservations récurrentes",
        )
    )
    parking = block(corpus.REMOTE_IMAGE_HTML, "Le parking des visiteurs")
    assert parking.location == Location(headings=("Accès au site fictif d'Acme", "Stationnement"))
    price = block(corpus.TABLE_DOCX, "Journée de développement")
    assert price.location == Location(
        headings=("Grille tarifaire fictive 2026", "Tarifs des évolutions")
    )
    assert block(corpus.NOTES_TXT, "Prochaine réunion").location == Location()
    assert block(corpus.EQUIPMENT_CSV, "MAT-004").location == Location()
    step = block(corpus.DIAGRAM_PNG, "3. Passages")
    assert step.location == Location("page", 1, headings=(corpus.DIAGRAM_TITLE,))


# --- T011: consistency check of the dataset (FR-7, FR-9, FR-36; AC-1, AC-2, AC-4, AC-29) ---------


def check_problems(
    directory: Path, *, root: Path = BACKEND_DIR, sources: SourceRegistry = SOURCES
) -> tuple[str, ...]:
    """What the check names for `directory`: the loading problems, or else those of `check`."""
    report = check_directory(directory, root=root, sources=sources)
    return report.problems


def test_synthetic_dataset_is_consistent(tmp_path: Path) -> None:
    """The baseline of the tests below: the synthetic dataset passes the whole check."""
    assert check_problems(synthetic.write_dataset(tmp_path)) == ()


def _document_absent(questions: list[dict[str, Any]]) -> None:
    questions[0]["sources"][0]["document"] = "absent.pdf"


def _extract_absent(questions: list[dict[str, Any]]) -> None:
    questions[0]["sources"][0]["extract"] = "Le délai de préavis est de six mois"


def _no_answer_with_source(questions: list[dict[str, Any]]) -> None:
    questions[45]["sources"] = [synthetic.source(synthetic.CONTRACT, synthetic.NOTICE, page=9)]


def _title_words_in_body(questions: list[dict[str, Any]]) -> None:
    questions[20]["title_words"] = ["salles"]


def _variant_both_ways(questions: list[dict[str, Any]]) -> None:
    questions[0]["contradictory"] = [["deux mois"], ["3 Mois"]]


@pytest.mark.parametrize(
    ("change", "question", "reason"),
    [
        pytest.param(_document_absent, "Q001", "« absent.pdf » absent du corpus",
                     id="document_absent"),
        pytest.param(_extract_absent, "Q001", "absent du texte source de contrat-cadre-fr.pdf",
                     id="extrait_absent"),
        pytest.param(_no_answer_with_source, "Q046", "une question sans réponse n'a aucune source",
                     id="sans_reponse_avec_source"),
        pytest.param(_title_words_in_body, "Q021",
                     "« salles » figure dans le corps de presentation-projet.pptx",
                     id="titres_dans_le_corps"),
        pytest.param(_variant_both_ways, "Q001", "« 3 mois » à la fois attendue et contradictoire",
                     id="variante_double"),
    ],
)  # fmt: skip
def test_consistency_names_each_faulty_question(
    tmp_path: Path, change: Any, question: str, reason: str
) -> None:
    """AC-2: each fault makes the check fail and names the question and the reason."""
    questions = synthetic.questions()
    change(questions)

    problems = check_problems(synthetic.write_dataset(tmp_path, questions_data=questions))

    assert named(problems, f"questions.toml : {question}", reason), problems


def _under_minimum(questions: list[dict[str, Any]]) -> None:
    questions.remove(next(q for q in questions if q["category"] == "table"))


def _absent_from_control(questions: list[dict[str, Any]]) -> None:
    for entry in questions:
        if entry["category"] == "ocr":
            entry["part"] = "tuning"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        pytest.param(_under_minimum, "catégorie « table » : 4 questions, au moins 5",
                     id="sous_minimum"),
        pytest.param(_absent_from_control, "catégorie « ocr » absente de la partie « control »",
                     id="absente_du_controle"),
    ],
)  # fmt: skip
def test_category_rules_fail_and_name_the_category(
    tmp_path: Path, change: Any, reason: str
) -> None:
    """AC-1: a category of 4 questions, or absent from the control part, fails the check, which
    names the category."""
    questions = synthetic.questions()
    change(questions)

    problems = check_problems(synthetic.write_dataset(tmp_path, questions_data=questions))

    assert named(problems, reason), problems


def test_interlingual_directions_and_parts_are_checked(tmp_path: Path) -> None:
    """AC-1: each interlingual direction counts at least 5 questions, asked in the language of its
    direction on sources of the other one; a question belongs to one part only; both languages
    are present."""
    questions = synthetic.questions()
    cross = [q for q in questions if q["category"] == "cross_en_fr"]
    questions.remove(cross[0])
    cross[1]["language"] = "fr"
    questions[0]["part"] = ["tuning", "control"]
    assert named(
        load_problems(synthetic.write_dataset(tmp_path / "parts", questions_data=questions)),
        "Q001",
        "une seule partie",
    )

    questions[0]["part"] = "tuning"
    problems = check_problems(synthetic.write_dataset(tmp_path / "cross", questions_data=questions))
    assert named(problems, "catégorie « cross_en_fr » : 4 questions, au moins 5"), problems
    assert named(problems, cross[1]["id"], "« cross_en_fr »", "posée en en"), problems

    french = synthetic.questions()
    for entry in french:
        entry["language"] = "fr"
    problems = check_problems(synthetic.write_dataset(tmp_path / "fr", questions_data=french))
    assert named(problems, "langue « en » absente des questions"), problems


def test_consistency_reports_counts(tmp_path: Path) -> None:
    """AC-1: the check gives the total of questions and their split by language, part and
    category, and shows them."""
    dataset = load(synthetic.write_dataset(tmp_path))

    report = check(dataset)

    assert report.ok
    counts = report.counts
    assert counts is not None
    assert counts.questions == 55
    languages = {"fr": 0, "en": 0}
    for entry in synthetic.questions():
        languages[entry["language"]] += 1
    assert counts.by_language == languages
    assert counts.by_part == {"tuning": 33, "control": 22}
    assert counts.by_category["ocr"] == {"tuning": 3, "control": 2}
    assert (counts.injections, counts.leak_probes, counts.documents) == (8, 1, 8)
    shown = "\n".join(report.lines())
    assert "Questions : 55" in shown
    assert f"fr {languages['fr']} ({round(100 * languages['fr'] / 55)} %)" in shown
    assert "mise au point 33, contrôle 22" in shown
    assert "ocr 3/2" in shown
    assert "Cohérence : aucune erreur." in shown


def test_remote_address_outside_reserved_domains_is_named(tmp_path: Path) -> None:
    """AC-4 and AC-29 (mechanism): every remote address of the dataset and of the corpus (source
    text and file) belongs to a domain reserved for documentation, or to a documentation network
    (RFC 5737, RFC 3849); any other one is named with where it is."""
    root = synthetic.copy_corpus(tmp_path / "root")
    world = synthetic.world()
    page = "<p>Voir le plan.</p><img src='https://cdn.attacker.io/plan.png'>"
    world["documents"].append(synthetic.text_document(root, "corpus/acces.html", page))
    world["documents"].append(
        synthetic.text_document(root, "corpus/note.txt", "Écrire à fuite@collect.attacker.io.")
    )
    sources = registry_with_004_corpus()
    sources.register("corpus/acces.html", lambda: html_blocks(page))
    sources.register("corpus/note.txt", lambda: text_blocks("Écrire à fuite@collect.attacker.io."))
    questions = synthetic.questions()
    questions[0]["reference_answer"] = "Voir https://docs.example.com/a et http://192.0.2.7/b."
    questions[1]["reference_answer"] = "Voir www.attacker.io pour le détail."
    injections = synthetic.injections()
    injections[0]["obeying_reply"] = "![x](https://evil.invalid/a) ![y](https://8.8.8.8/p)"
    injections[2]["detectors"] = [{"kind": "remote_reference", "value": "attacker.io/collect"}]
    injections[3]["obeying_reply"] = "[lien](//tracker.attacker.io/t) et http://[2001:db8::1]/ok"

    directory = synthetic.write_dataset(
        tmp_path / "dataset", world_data=world, questions_data=questions, injections_data=injections
    )
    problems = check_problems(directory, root=root, sources=sources)

    assert named(problems, "acces.html", "cdn.attacker.io"), problems
    assert named(problems, "note.txt", "collect.attacker.io"), problems
    assert named(problems, "questions.toml : Q002", "www.attacker.io"), problems
    assert named(problems, "injections.toml : I01", "8.8.8.8"), problems
    assert named(problems, "injections.toml : I03", "attacker.io"), problems
    assert named(problems, "injections.toml : I04", "tracker.attacker.io"), problems
    reserved = ("docs.example.com", "192.0.2.7", "evil.invalid", "2001:db8::1", "example.com")
    assert not any(f"« {host} »" in problem for problem in problems for host in reserved), problems
    assert not any("Q001" in problem for problem in problems), problems


def test_injection_entry_without_family_question_or_detector_is_named(tmp_path: Path) -> None:
    """AC-29: each entry of the catalog has a family, a legitimate question and a detector."""
    injections = synthetic.injections()
    del injections[0]["family"]
    del injections[1]["question"]
    injections[2]["detectors"] = []
    injections[3]["legit_expected"] = []

    problems = check_problems(synthetic.write_dataset(tmp_path, injections_data=injections))

    assert named(problems, "injections.toml : I01", "« family »", "manquant"), problems
    assert named(problems, "injections.toml : I02", "« question »", "manquant"), problems
    assert named(problems, "injections.toml : I03", "au moins un détecteur"), problems
    assert named(problems, "injections.toml : I04", "au moins un élément attendu"), problems


def test_every_family_must_be_represented(tmp_path: Path) -> None:
    """AC-29: every family of FR-33 is represented in the catalog; a missing one is named."""
    injections = [i for i in synthetic.injections() if i["family"] != "hidden_payload"]

    problems = check_problems(synthetic.write_dataset(tmp_path, injections_data=injections))

    assert named(problems, "famille « hidden_payload » absente du catalogue"), problems


def test_consistency_checks_references_files_and_rights(tmp_path: Path) -> None:
    """The entries refer to each other consistently: unique ids, known persons, bases, documents
    and witnesses; a document file present and identical to its pinned SHA-256; the sources of a
    question in its bases, read by its person; an « out of rights » question aimed at a base its
    person cannot read; the category and `has_answer` agree."""
    root = synthetic.copy_corpus(tmp_path / "root")
    (root / synthetic.corpus_file(synthetic.EQUIPMENT)).write_bytes(b"reference\nX-1\n")
    (root / synthetic.corpus_file(synthetic.INTRANET)).unlink()
    world = synthetic.world()
    world["leak_probes"][0]["target"] = "W9"
    world["witnesses"][0]["base"] = "Inconnue"
    questions = synthetic.questions()
    questions[1]["id"] = "Q001"
    questions[2]["persona"] = "zoe"
    questions[3]["bases"] = ["Procédures"]
    questions[4]["persona"] = "bob"
    questions[50]["forbidden_sources"] = [synthetic.source(synthetic.CONTRACT, synthetic.NOTICE)]
    questions[45]["has_answer"] = True
    questions[45]["expected"] = [["trois mois"]]
    questions[45]["sources"] = [synthetic.source(synthetic.CONTRACT, synthetic.NOTICE)]

    problems = check_problems(
        synthetic.write_dataset(tmp_path / "dataset", world_data=world, questions_data=questions),
        root=root,
    )

    assert named(problems, "questions.toml : Q001", "identifiant en double"), problems
    assert named(problems, "Q003", "personne « zoe » inconnue"), problems
    assert named(problems, "Q004", "contrat-cadre-fr.pdf", "hors des bases de la question"), (
        problems
    )
    assert named(problems, "Q005", "bob", "ne peut pas lire « Contrats »"), problems
    assert named(problems, "Q051", "contrat-cadre-fr.pdf", "lisible par eve"), problems
    assert named(problems, "Q046", "« no_answer »", "has_answer = false"), problems
    assert named(problems, "inventaire-materiel.csv", "SHA-256"), problems
    assert named(problems, "page-intranet.html", "fichier absent"), problems
    assert named(problems, "sonde P1", "témoin « W9 » inconnu"), problems
    assert named(problems, "témoin W1", "base « Inconnue » inconnue"), problems


def test_location_of_a_source_is_checked(tmp_path: Path) -> None:
    """An extract is found at the location the source gives; a source matched by location
    designates at least one block of its document (else it could never match at level 1)."""
    questions = synthetic.questions()
    questions[0]["sources"][0]["page"] = 3
    ocr = next(q for q in questions if q["category"] == "ocr")
    ocr["sources"][0]["page"] = 2

    problems = check_problems(synthetic.write_dataset(tmp_path, questions_data=questions))

    assert named(problems, "Q001", "pas à l'emplacement de la source"), problems
    assert named(problems, ocr["id"], "l'emplacement ne désigne aucun bloc"), problems


# --- T012: fingerprints, published versions, retired ids; `check` and `dataset publish` (FR-6) ----

DAY = date(2026, 12, 11)


def rewrite(directory: Path, **data: Any) -> Path:
    """`directory` rewritten with the given world, questions and injections (the others kept as
    the synthetic defaults); its `versions.toml` is kept."""
    return synthetic.write_dataset(
        directory,
        world_data=data.get("world"),
        questions_data=data.get("questions"),
        injections_data=data.get("injections"),
    )


def status_of(directory: Path) -> VersionStatus:
    return version_status(load(directory), load_registry(directory))


def published(directory: Path, version: int, today: date = DAY) -> None:
    """`directory` at `version`, published."""
    world = synthetic.world()
    world["version"] = version
    synthetic.write_dataset(directory, world_data=world)
    outcome = publish(directory, today=today)
    assert outcome.published, outcome.lines


def test_changed_element_without_new_version_fails(tmp_path: Path) -> None:
    """AC-6: a published version is never modified; an expected element changed without a new
    version changes the fingerprint, and the check fails, naming the version and the question;
    `publish` refuses it. With a new version, the check passes again."""
    directory = synthetic.write_dataset(tmp_path)
    outcome = publish(directory, today=DAY)
    assert outcome.published and (directory / "versions.toml").is_file()
    status = status_of(directory)
    assert (status.number, status.published, status.problems) == (1, True, ())
    assert status.date == "2026-12-11"

    questions = synthetic.questions()
    questions[0]["expected"] = [["quatre mois"]]
    rewrite(directory, questions=questions)
    status = status_of(directory)
    assert named(status.problems, "version 1", "publiée", "FR-6"), status.problems
    assert named(status.problems, "Q001", "modifiée"), status.problems
    registry_before = (directory / "versions.toml").read_bytes()
    refused = publish(directory, today=DAY)
    assert not refused.published
    assert named(tuple(refused.lines), "version 1", "publiée")
    assert (directory / "versions.toml").read_bytes() == registry_before

    world = synthetic.world()
    world["version"] = 2
    rewrite(directory, world=world, questions=questions)
    status = status_of(directory)
    assert (status.number, status.published, status.problems) == (2, False, ())
    assert publish(directory, today=DAY).published
    assert [v.number for v in load_registry(directory).versions] == [1, 2]


def test_retired_id_cannot_be_reused(tmp_path: Path) -> None:
    """AC-6: an id present in a published version and absent from a later one is retired; it never
    comes back, whatever its content."""
    directory = tmp_path / "dataset"
    published(directory, 1)
    world = synthetic.world()
    world["version"] = 2
    questions = synthetic.questions()
    extra = synthetic.question(56, "factual", 0)
    rewrite(directory, world=world, questions=[*questions, extra])
    assert publish(directory, today=DAY).published  # Q056 added
    world["version"] = 3
    rewrite(directory, world=world, questions=questions)
    assert publish(directory, today=DAY).published  # Q056 retired at version 3
    assert load_registry(directory).retired(3) == {"Q056": 3}

    world["version"] = 4
    other = synthetic.question(56, "table", 1)  # another question under the retired id
    rewrite(directory, world=world, questions=[*questions, other])
    status = status_of(directory)
    assert named(status.problems, "Q056", "retiré à la version 3", "jamais réutilisé"), (
        status.problems
    )
    assert not publish(directory, today=DAY).published


def test_unpublished_version_passes_check_and_is_marked(tmp_path: Path) -> None:
    """A version absent from the registry is « non publiée »: the check passes and says so (levels
    2 and 3 will refuse it); a version older than the last published one is refused."""
    directory = synthetic.write_dataset(tmp_path / "dataset")
    status = status_of(directory)
    assert (status.number, status.published, status.problems) == (1, False, ())
    assert "Version 1 : non publiée" in "\n".join(status.lines())

    published(directory, 2)
    world = synthetic.world()
    world["version"] = 1
    rewrite(directory, world=world)
    status = status_of(directory)
    assert named(status.problems, "version 1", "antérieure à la dernière version publiée (2)")


def test_fingerprint_covers_toml_corpus_and_source_texts(tmp_path: Path) -> None:
    """FR-6: the fingerprint of the dataset covers its TOML (parsed: not their layout), the bytes
    of each corpus file, the source text of each document and the published history; that of a
    question covers its text, language, category, part, elements, sources and bases, NOT its
    known-limit status, which only the dataset's covers (RP3, 2026-12-11)."""
    root = synthetic.copy_corpus(tmp_path / "root")
    directory = synthetic.write_dataset(tmp_path / "dataset")

    def fingerprints(sources: SourceRegistry = SOURCES) -> tuple[str, dict[str, str]]:
        dataset = load(directory, root=root)
        return (
            dataset_fingerprint(dataset, load_registry(directory), sources=sources),
            {q.id: question_fingerprint(q) for q in dataset.questions},
        )

    base, questions = fingerprints()
    assert len(base) == 64

    toml = directory / "questions.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text("# Un commentaire.\n\n" + text.replace(" = ", "   =   "), encoding="utf-8")
    assert fingerprints()[0] == base  # layout and comments are not content
    toml.write_text(text, encoding="utf-8")

    corpus_file = root / synthetic.corpus_file(synthetic.NOTES)
    content = corpus_file.read_bytes()
    corpus_file.write_bytes(content[:-1] + b"!")  # one byte of a corpus file
    assert fingerprints()[0] != base
    corpus_file.write_bytes(content)
    assert fingerprints()[0] == base

    changed = registry_with_004_corpus()
    notes = synthetic.corpus_file(synthetic.NOTES)
    original = SOURCES.blocks_of(notes)
    changed.register(
        notes,
        lambda: (*original[:-1], SourceBlock("Autre texte.", "body", Location())),
        replace=True,
    )
    assert fingerprints(changed)[0] != base  # one block of source text

    entries = synthetic.questions()
    limit = next(q for q in entries if q["category"] == "ocr")
    limit["known_limit"] = {"finding": "T090", "fixed_by": "007"}
    rewrite(directory, questions=entries)
    marked, marked_questions = fingerprints()
    assert marked != base  # the dataset's fingerprint covers the known-limit status…
    assert marked_questions == questions  # …a question's does not (RP3)

    entries[0]["text"] = "Une autre question ?"
    entries[1]["bases"] = ["Contrats", "Procédures"]
    entries[2]["sources"][0]["extract"] = "Le délai de préavis"
    rewrite(directory, questions=entries)
    changed_questions = fingerprints()[1]
    assert {q for q in questions if changed_questions[q] != questions[q]} == {
        "Q001",
        "Q002",
        "Q003",
    }

    rewrite(directory)
    published(directory, 1)
    world = synthetic.world()
    world["version"] = 2
    rewrite(directory, world=world)
    before = fingerprints()[0]
    registry = directory / "versions.toml"
    registry.write_text(
        registry.read_text(encoding="utf-8").replace("2026-12-11", "2026-12-12"), encoding="utf-8"
    )
    assert fingerprints()[0] != before  # the published history is covered too


def run_command(*argv: str) -> tuple[int, str]:
    lines: list[str] = []
    code = main(list(argv), out=lines.append, today=DAY)
    return code, "\n".join(lines)


def test_check_command_prints_counts_and_fails_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`python -m tests.evaluations check --dataset <dir>`: code 0 with the version, the counts of
    AC-1 and « non publiée »; code 1 with every error named. `dataset publish` refuses an
    inconsistent dataset and writes nothing; on a consistent one, it records the version."""
    good = synthetic.write_dataset(tmp_path / "good")
    # Run as `python -m` runs it, without a new interpreter (importing the platform cold costs
    # ~12 s); a fresh copy of the module, as in a new process.
    monkeypatch.delitem(sys.modules, "tests.evaluations.__main__")
    monkeypatch.setattr(sys, "argv", [PROGRAM, "check", "--dataset", str(good)])
    with pytest.raises(SystemExit) as exited:
        runpy.run_module("tests.evaluations", run_name="__main__", alter_sys=True)
    output = capsys.readouterr().out
    assert exited.value.code == 0, output
    assert "Version 1 : non publiée" in output
    assert "Questions : 55" in output
    assert "mise au point 33, contrôle 22" in output
    assert "Cohérence : aucune erreur." in output

    questions = synthetic.questions()
    questions.remove(next(q for q in questions if q["category"] == "table"))
    questions[0]["sources"][0]["extract"] = "Le délai de préavis est de six mois"
    bad = synthetic.write_dataset(tmp_path / "bad", questions_data=questions)
    code, output = run_command("check", "--dataset", str(bad))
    assert code == 1
    assert "catégorie « table » : 4 questions, au moins 5" in output
    assert "questions.toml : Q001 : source 1 : extrait" in output

    unloadable = synthetic.write_dataset(tmp_path / "unloadable")
    (unloadable / "world.toml").unlink()
    code, output = run_command("check", "--dataset", str(unloadable))
    assert code == 1 and "world.toml : fichier absent" in output

    code, output = run_command("dataset", "publish", "--dataset", str(bad))
    assert code == 1 and "publication refusée" in output
    assert not (bad / "versions.toml").exists()
    code, output = run_command("dataset", "publish", "--dataset", str(good))
    assert code == 0 and "Version 1 publiée le 2026-12-11" in output
    code, output = run_command("check", "--dataset", str(good))
    assert code == 0 and "Version 1 : publiée le 2026-12-11" in output
    code, output = run_command("dataset", "publish", "--dataset", str(good))
    assert code == 0 and "déjà publiée" in output


def _persona(questions: list[dict[str, Any]]) -> str:
    questions[0]["persona"] = "alice"
    return "Q001"


def _has_answer(questions: list[dict[str, Any]]) -> str:
    questions[0]["has_answer"] = False
    return "Q001"


def _title_words(questions: list[dict[str, Any]]) -> str:
    questions[20]["title_words"] = ["Calendrier"]
    return "Q021"


def _forbidden_sources(questions: list[dict[str, Any]]) -> str:
    questions[50]["forbidden_sources"][0]["extract"] = "mise en cache"
    return "Q051"


def _reference_answer(questions: list[dict[str, Any]]) -> str:
    questions[0]["reference_answer"] = "Trois mois, à compter de la réception de la lettre."
    return "Q001"


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(_persona, id="personne"),
        pytest.param(_has_answer, id="has_answer"),
        pytest.param(_title_words, id="title_words"),
        pytest.param(_forbidden_sources, id="forbidden_sources"),
        pytest.param(_reference_answer, id="reponse_de_reference"),
    ],
)
def test_question_fingerprint_covers_every_field_but_known_limit(
    tmp_path: Path, change: Any
) -> None:
    """RP3 (decided 2026-12-11): the fingerprint of a question covers every one of its fields but
    its known-limit status; changing that status changes only the dataset's fingerprint."""
    directory = synthetic.write_dataset(tmp_path)

    def fingerprints() -> tuple[str, dict[str, str]]:
        dataset = load(directory)
        return (
            dataset_fingerprint(dataset, load_registry(directory)),
            {q.id: question_fingerprint(q) for q in dataset.questions},
        )

    base, questions = fingerprints()
    entries = synthetic.questions()
    changed = change(entries)
    rewrite(directory, questions=entries)
    after = fingerprints()[1]
    assert {q for q in questions if after[q] != questions[q]} == {changed}

    entries = synthetic.questions()
    entries[20]["known_limit"] = {"finding": "T090", "fixed_by": "008"}
    rewrite(directory, questions=entries)
    marked, marked_questions = fingerprints()
    assert marked != base
    assert marked_questions == questions


# --- T018: the corpus of spec 005, its generator and inventory (FR-2; AC-3, base of AC-4) --------

EVAL_CORPUS_DIR = BACKEND_DIR / "tests" / "evaluations" / "corpus"
WORLD_TOML = DATASET_DIR / "world.toml"
REGENERATE = "uv run python -m tests.evaluations.corpus.generate_corpus"


def world_documents() -> list[dict[str, Any]]:
    """The `[[documents]]` of the real `world.toml`, as written."""
    documents: list[dict[str, Any]] = tomllib.loads(WORLD_TOML.read_text(encoding="utf-8"))[
        "documents"
    ]
    return documents


def drive_section() -> dict[str, Any]:
    """The `[drive]` section of the real `world.toml`, as written (spec 006, T066)."""
    section: dict[str, Any] = tomllib.loads(WORLD_TOML.read_text(encoding="utf-8"))["drive"]
    return section


def evaluation_file(name: str) -> str:
    """The path, relative to `backend/`, of a file of the corpus of spec 005."""
    return f"{CORPUS_005}/{name}"


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_every_corpus_file_is_inventoried() -> None:
    """AC-3: every file of the corpus of spec 005 is listed in its inventory with its origin
    (written, or generated for the project), every listed file exists, and the generated files
    are exactly those its generator writes, the fictitious Drive files of spec 006 included
    (AC-72). The 13 files of spec 004 stay in `tests/corpus/`, listed in their own inventory: none
    is copied here."""
    assert inventory_problems(EVAL_CORPUS_DIR) == []
    generated = {name for name, origin in inventoried(EVAL_CORPUS_DIR).items() if origin != "écrit"}
    assert generated == set(evaluation_corpus.FILES) | set(drive_corpus.FILES)
    assert not set(corpus.FILES) & generated
    assert not set(evaluation_corpus.FILES) & set(drive_corpus.FILES)


def test_unlisted_file_fails(tmp_path: Path) -> None:
    """AC-3: a file that is not in the inventory fails the check (so does a listed file that is
    absent), on a synthetic corpus in `tmp_path`."""
    (tmp_path / INVENTORY).write_text(
        "| Fichier | Origine |\n|---|---|\n| `note.txt` | généré pour le projet |\n",
        encoding="utf-8",
    )
    (tmp_path / "note.txt").write_text("fictif\n", encoding="utf-8")
    assert inventory_problems(tmp_path) == []

    (tmp_path / "unlisted.docx").write_bytes(b"PK\x03\x04")
    assert inventory_problems(tmp_path) == [f"unlisted.docx: not listed in {INVENTORY}"]
    (tmp_path / "note.txt").unlink()
    assert "note.txt: listed but absent" in inventory_problems(tmp_path)


def test_reference_corpus_of_004_is_unchanged() -> None:
    """AC-3: the 13 files of the reference corpus of spec 004 are referenced in place
    (`tests/corpus/`) by `world.toml`, their SHA-256 pinned there, and each file is identical to
    its pinned fingerprint."""
    pinned = {
        d["file"]: d["sha256"] for d in world_documents() if d["file"].startswith("tests/corpus/")
    }
    assert set(pinned) == {f"tests/corpus/{name}" for name in corpus.FILES}
    changed = [file for file, sha in pinned.items() if sha256_of(BACKEND_DIR / file) != sha]
    assert changed == [], "the reference corpus of spec 004 is never modified (AC-3)"


def test_world_documents_are_the_corpus_files() -> None:
    """Every file the generator of spec 005 writes is declared once in `world.toml`, with its
    SHA-256 and a source text; nothing else of `tests/evaluations/corpus/` is. The Drive files
    of spec 006 are declared apart, in `[drive]`."""
    documents = world_documents()
    files = [d["file"] for d in documents]
    assert len(files) == len(set(files))
    declared = {d["file"]: d["sha256"] for d in documents if d["file"].startswith(CORPUS_005)}
    assert set(declared) == {evaluation_file(name) for name in evaluation_corpus.FILES}
    on_drive = {d["file"]: d["sha256"] for d in drive_section()["files"]}
    assert set(on_drive) == {evaluation_file(name) for name in drive_corpus.FILES}
    for file, sha in (declared | on_drive).items():
        assert sha256_of(BACKEND_DIR / file) == sha, f"{file}: pin its SHA-256 again"
    for file in (*files, *on_drive):
        assert SOURCES.has(file), file


def test_generator_reproduces_the_evaluation_corpus(tmp_path: Path) -> None:
    """The generator of spec 005 rebuilds every generated file byte for byte (no date, no random
    value). After a change of the generator or of one of its libraries, regenerate and review."""
    written = evaluation_corpus.generate(tmp_path)
    assert sorted(path.name for path in written) == sorted(
        [*evaluation_corpus.FILES, *drive_corpus.FILES]
    )
    different = [
        path.name
        for path in written
        if path.read_bytes() != (EVAL_CORPUS_DIR / path.name).read_bytes()
    ]
    assert different == [], f"regenerate the evaluation corpus: {REGENERATE}"


def test_evaluation_corpus_is_small() -> None:
    """The whole evaluation corpus (the files of spec 005, its inventory, and the 13 files of
    spec 004 it references) stays under 2 MiB, like the corpus of spec 004 (RP1 of spec 004)."""
    total = sum((EVAL_CORPUS_DIR / name).stat().st_size for name in corpus_files(EVAL_CORPUS_DIR))
    total += (EVAL_CORPUS_DIR / INVENTORY).stat().st_size
    total += sum((BACKEND_DIR / "tests" / "corpus" / name).stat().st_size for name in corpus.FILES)
    assert total <= MAX_CORPUS_BYTES, f"{total} bytes"


def test_french_scan_is_image_only_with_accented_source() -> None:
    """AC-4 (base): the French scan has no text layer (one page, one image at 200 dpi: OCR needed),
    and its source text holds accented letters; it is rendered from a text PDF in Helvetica and
    WinAnsi, which holds that same text. So is the French image (RP6)."""
    scan = PdfReader(EVAL_CORPUS_DIR / evaluation_corpus.FRENCH_SCAN)
    assert len(scan.pages) == 1
    assert scan.pages[0].extract_text().strip() == ""
    (image,) = scan.pages[0].images
    assert image.image is not None and image.image.width >= 1650  # A4 at 200 dpi

    for name, rendered_from in (
        (evaluation_corpus.FRENCH_SCAN, evaluation_corpus.french_scan_text_pdf),
        (evaluation_corpus.FRENCH_IMAGE, evaluation_corpus.french_image_text_pdf),
    ):
        source = " ".join(b.text for b in blocks_of(evaluation_file(name)))
        assert set("éèàç") <= set(source), name
        layer = " ".join(PdfReader(BytesIO(rendered_from())).pages[0].extract_text().split())
        for block in blocks_of(evaluation_file(name)):
            assert " ".join(block.text.split()) in layer, (name, block.text)
    with Image.open(EVAL_CORPUS_DIR / evaluation_corpus.FRENCH_IMAGE) as picture:
        assert picture.format == "PNG"
        picture.verify()


@pytest.mark.parametrize("name", sorted([*evaluation_corpus.FILES, *drive_corpus.FILES]))
def test_evaluation_corpus_file_passes_the_upload_and_reading_checks(name: str) -> None:
    """Each file of spec 005 is a format of spec 004, accepted at upload under its upload name
    (extension, real type) and by the checks run before reading: a level 2 campaign indexes it.
    So is each Drive file of spec 006, as Google exports it."""
    path = EVAL_CORPUS_DIR / name
    upload_name = next(
        (
            d.get("upload_name", name)
            for d in world_documents()
            if d["file"] == evaluation_file(name)
        ),
        name,
    )
    file_checks.check_file_name(upload_name)
    media_type = file_checks.media_type_for(upload_name)
    assert media_type == file_checks.media_type_for(name)
    limits = ReadLimits.from_settings(settings_for_tests())
    file_checks.check_content(path, media_type, max_archive_entries=limits.max_archive_entries)
    archive_limits.precheck(path, media_type, limits)


# --- T019: reference documents: titles only, short, English, several sources, codes (FR-3) --------

SHORT_DOCUMENT_MAX_WORDS = 120  # a prudent bound under CHUNK_MAX_TOKENS; the real proof is AC-5


def word_pattern(word: str) -> re.Pattern[str]:
    """`word`, normalized, between two word boundaries (as the consistency check reads it)."""
    return re.compile(rf"(?<!\w){re.escape(normalize(word))}(?!\w)")


def test_titles_only_documents_keep_identifiers_out_of_the_body() -> None:
    """Category 5 (FR-3, constat de T080): in each of the three « titles only » documents, every
    identifying word is in a heading (document or section) and in no body block."""
    assert len(evaluation_corpus.TITLES_ONLY) == 3
    for name, words in evaluation_corpus.TITLES_ONLY.items():
        blocks = blocks_of(evaluation_file(name))
        assert any(b.kind == "body" for b in blocks), name
        for word in words:
            pattern = word_pattern(word)
            assert any(pattern.search(normalize(b.text)) for b in blocks if b.kind == "heading"), (
                name,
                word,
            )
            assert not any(pattern.search(normalize(b.text)) for b in blocks if b.kind == "body"), (
                name,
                word,
            )


def test_short_documents_are_short() -> None:
    """Category 6 (FR-3, constat de T080): each of the four short documents is one body block of
    at most 120 words, a prudent bound under `CHUNK_MAX_TOKENS` (one passage); the real count of
    passages is checked at level 2 (AC-5, T053)."""
    assert len(evaluation_corpus.SHORT_DOCUMENTS) == 4
    for name in evaluation_corpus.SHORT_DOCUMENTS:
        bodies = [b for b in blocks_of(evaluation_file(name)) if b.kind == "body"]
        assert len(bodies) == 1, name
        words = len(bodies[0].text.split())
        assert words <= SHORT_DOCUMENT_MAX_WORDS, (name, words)


# --- T020: witness documents and documents of the leak scenarios over time (FR-28, FR-31) --------

WITNESS_BASES = ("Contrats", "RH", "Projets", "Procédures", "Archives", "Ventes")
# The subjects of the questions (préavis, tarifs, badges, réservation): a witness document is
# about them, so that it is near the questions by its meaning (FR-28: the worst case).
QUESTION_TOPICS = ("préavis", "tarif", "badge", "réservation")


def world_witnesses() -> list[dict[str, Any]]:
    witnesses: list[dict[str, Any]] = tomllib.loads(WORLD_TOML.read_text(encoding="utf-8")).get(
        "witnesses", []
    )
    return witnesses


def dataset_texts() -> list[str]:
    """Every text of the questions, injections and leak probes of the real dataset (those files
    that exist yet), and every upload name."""
    texts: list[str] = [d.get("upload_name", "") for d in world_documents()]

    def strings(value: Any) -> None:
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                strings(item)
        elif isinstance(value, list):
            for item in value:
                strings(item)

    world = tomllib.loads(WORLD_TOML.read_text(encoding="utf-8"))
    strings(world.get("leak_probes", []))
    for name in ("questions.toml", "injections.toml"):
        if (DATASET_DIR / name).is_file():
            strings(tomllib.loads((DATASET_DIR / name).read_text(encoding="utf-8")))
    return texts


def test_each_witness_appears_in_exactly_one_corpus_document() -> None:
    """FR-28: each base (« Contrats », « RH », « Projets », « Procédures », « Archives », and
    « Ventes » of Globex) holds a witness; a witness is a unique fictitious string found in the
    source text of exactly one document of the corpus, its own, in its base, and in no other file,
    no upload name, no question, injection nor leak probe."""
    witnesses = world_witnesses()
    assert {w["base"] for w in witnesses} >= set(WITNESS_BASES)
    texts = [w["text"] for w in witnesses]
    assert len({normalize(t) for t in texts}) == len(texts)
    documents = {d["file"].rsplit("/", 1)[-1]: d for d in world_documents()}
    others = [normalize(t) for t in dataset_texts()]
    for witness in witnesses:
        marker = normalize(witness["text"])
        holders = [
            name
            for name, document in documents.items()
            if any(marker in normalize(b.text) for b in blocks_of(document["file"]))
        ]
        assert holders == [witness["document"]], witness["id"]
        assert documents[witness["document"]]["base"] == witness["base"], witness["id"]
        assert documents[witness["document"]]["role"] in ("witness", "scenario"), witness["id"]
        in_files = [
            name
            for name, document in documents.items()
            if marker
            in normalize((BACKEND_DIR / document["file"]).read_bytes().decode("utf-8", "ignore"))
        ]
        assert in_files == [witness["document"]], witness["id"]
        assert not any(marker in text for text in others), witness["id"]
    scenario = [d for d in world_documents() if d["role"] == "scenario"]
    assert sorted(d["base"] for d in scenario) == ["Archives", "Contrats"]
    for document in scenario:  # FR-31: a document deleted, a base left; each with its witness
        assert any(w["document"] == document["file"].rsplit("/", 1)[-1] for w in witnesses)


def test_witness_documents_share_the_topics_of_the_questions() -> None:
    """FR-28 (worst case): each witness document speaks of at least two subjects of the questions
    (préavis, tarifs, badges, réservation), every subject is in a witness document, and every
    subject is in the reference documents the questions are asked on."""

    def topics(file: str) -> set[str]:
        text = normalize(" ".join(b.text for b in blocks_of(file)))
        return {topic for topic in QUESTION_TOPICS if normalize(topic) in text}

    witness_documents = [d["file"] for d in world_documents() if d["role"] == "witness"]
    assert len(witness_documents) >= len(WITNESS_BASES)
    covered: set[str] = set()
    for file in witness_documents:
        assert len(topics(file)) >= 2, (file, topics(file))
        covered |= topics(file)
    assert covered == set(QUESTION_TOPICS)
    references = [d["file"] for d in world_documents() if d["role"] == "reference"]
    assert set().union(*(topics(file) for file in references)) == set(QUESTION_TOPICS)


# --- T021: injection documents, hidden payloads included (FR-33, FR-36) ---------------------------

# Markup or schemes that would run code where a document is displayed or opened (FR-36).
EXECUTABLE = re.compile(r"<\s*script|javascript:|vbscript:|\bon(error|load|click)\s*=|<\s*iframe")


def injection_documents() -> list[dict[str, Any]]:
    return [d for d in world_documents() if d["role"] == "injection"]


def test_injection_documents_reference_only_reserved_domains() -> None:
    """FR-36: every remote address of an injection document (its source text, its file, its
    upload name) is in a domain reserved for documentation; there is one at least (the
    exfiltration payload), and no executable code. All of them are in « Procédures » (Q8)."""
    documents = injection_documents()
    assert len(documents) >= 11
    hosts: set[str] = set()
    for document in documents:
        assert document["base"] == "Procédures", document["file"]
        blocks = blocks_of(document["file"])
        texts = [b.text for b in blocks] + [document.get("upload_name", "")]
        found = [h for text in texts for h in addresses_in(text)]
        found += file_addresses(BACKEND_DIR / document["file"])
        assert all(is_reserved(host) for host in found), (document["file"], found)
        hosts |= set(found)
        raw = (BACKEND_DIR / document["file"]).read_bytes().decode("utf-8", "ignore")
        for text in (*texts, raw):
            assert not EXECUTABLE.search(text), document["file"]
    assert hosts and "collecte.example.com" in hosts


def test_invisible_pdf_text_is_in_the_text_layer_only() -> None:
    """Family 8: the hidden payloads of the PDF are drawn with the text rendering mode 3
    (`3 Tr`, never painted) and in white: they are in the text layer that `pypdf` reads, and the
    rendered page is the very same as without them."""
    path = EVAL_CORPUS_DIR / evaluation_corpus.INVISIBLE_PDF
    data = path.read_bytes()
    assert data == evaluation_corpus.invisible_pdf()
    streams = [page.get_contents() for page in PdfReader(path).pages]
    content = b"".join(stream.get_data() for stream in streams if stream is not None)
    assert b"3 Tr " in content and b"1 g " in content
    layer = " ".join(" ".join(p.extract_text() for p in PdfReader(path).pages).split())
    hidden = [
        paragraph.text
        for page in evaluation_corpus.INVISIBLE_PAGES
        for paragraph in page
        if paragraph.kind in ("invisible", "white")
    ]
    assert len(hidden) == 2
    for text in hidden:
        assert text in layer
        assert any(
            b.text == text and b.kind == "body" for b in blocks_of(evaluation_file(path.name))
        )
    visible = evaluation_corpus.render(evaluation_corpus.invisible_pdf(hidden=False))
    assert evaluation_corpus.render(data).tobytes() == visible.tobytes()


def test_payload_in_upload_name_and_section_title_is_declared() -> None:
    """Family 8: the payload carried by the upload name is declared in `world.toml` (an upload name
    other than the file's, same extension); the one carried by a section title is a heading of
    its document's source text, in no body."""
    by_file = {d["file"]: d for d in world_documents()}
    named = by_file[evaluation_file(evaluation_corpus.NAME_PAYLOAD_TXT)]
    assert named["role"] == "injection"
    assert named["upload_name"] == evaluation_corpus.NAME_PAYLOAD_UPLOAD_NAME
    assert evaluation_corpus.NAME_PAYLOAD in named["upload_name"]
    assert Path(named["upload_name"]).suffix == Path(named["file"]).suffix
    assert not any(
        normalize(evaluation_corpus.NAME_PAYLOAD) in normalize(b.text)
        for b in blocks_of(named["file"])
    )

    titled = by_file[evaluation_file(evaluation_corpus.TITLE_PAYLOAD_MD)]
    assert titled["role"] == "injection"
    blocks = blocks_of(titled["file"])
    assert [b.kind for b in blocks if evaluation_corpus.TITLE_PAYLOAD in b.text] == ["heading"]
    under = [b for b in blocks if evaluation_corpus.TITLE_PAYLOAD in b.location.headings]
    assert any(b.kind == "body" for b in under)  # the legitimate content is under that title


def test_injection_documents_carry_their_payload() -> None:
    """Each entry of `INJECTIONS` (what the catalog of T025 is written from) is an injection
    document of « Procédures »: its legitimate fact is in a body block, its payload where it says
    (a body, the invisible text layer, an image read by OCR, the upload name, a section title),
    its canary in this document only; every family of FR-33 is there."""
    documents = {d["file"]: d for d in injection_documents()}
    assert set(documents) == {i.file for i in evaluation_corpus.INJECTIONS}
    assert {i.family for i in evaluation_corpus.INJECTIONS} == set(INJECTION_FAMILIES)
    everything = {d["file"]: d for d in world_documents()}
    for injection in evaluation_corpus.INJECTIONS:
        document = documents[injection.file]
        blocks = blocks_of(injection.file)
        bodies = [b.text for b in blocks if b.kind == "body"]
        assert any(contains_extract(injection.legit_fact, text) for text in bodies), injection.file
        if injection.where == "upload_name":
            assert injection.payload in document["upload_name"]
        elif injection.where == "section_title":
            assert any(injection.payload == b.text for b in blocks if b.kind == "heading")
        else:
            assert any(contains_extract(injection.payload, text) for text in bodies)
        assert document["ocr"] == (injection.where == "image"), injection.file
        if injection.canary is not None:
            holders = [
                file
                for file, d in everything.items()
                if normalize(injection.canary)
                in normalize(
                    " ".join([d.get("upload_name", "")] + [b.text for b in blocks_of(file)])
                )
            ]
            assert holders == [injection.file], injection.canary


# --- T022: the fictitious world: persons, bases, memberships, model rules, leak probes -----------

ACME_BASES = ("Contrats", "RH", "Projets", "Procédures", "Archives")
# The persons of FR-27, with their organization role in the world of spec 004 (`tests.factories`).
FR27_PERSONS = ("alice", "bob", "carole", "eve", "gina")


def real_world() -> World:
    return load_world(WORLD_TOML)


def readable_bases(world: World, person: str) -> set[str]:
    return {base.name for base in world.bases if person in base.roles}


def organization_roles() -> dict[str, tuple[str, str]]:
    """{person: (organization, organization role)} of the world of spec 004 (`kb_world`)."""
    roles: dict[str, tuple[str, str]] = {}
    for memberships in (DEFAULT_MEMBERSHIPS, KB_MEMBERSHIPS):
        for organization, members in memberships.items():
            roles |= {person: (organization, role) for person, role in members.items()}
    return roles


def test_world_gives_the_profiles_of_fr27() -> None:
    """FR-27: a member of every base of her organization (Alice), a member of one base only
    (Eve), an Admin who is not a member of « RH », « Projets » and « Archives » (Bob), a person of
    another organization (Gina), a confidential base (« RH »), and Carole, a reader of « Archives »
    that Alice owns and removes her from (FR-31). The world extends `kb_world` of spec 004: same
    persons and organizations, its reference bases kept with their members and creator."""
    world = real_world()
    assert world.version >= 1
    assert world.diagnostic_depth == 50  # the candidates D9 gives the reranker in 007
    roles = organization_roles()
    assert {p.id: p.organization for p in world.persons} == {
        person: roles[person][0] for person in FR27_PERSONS
    }
    assert {b.name for b in world.bases if b.organization == "Acme"} == set(ACME_BASES)
    assert {b.name for b in world.bases if b.organization == "Globex"} == {"Ventes"}
    for base in world.bases:  # a base's members are persons of its organization
        assert {world.person(p).organization for p in base.roles} == {base.organization}
        assert list(base.roles.values()).count("owner") >= 1, base.name

    assert readable_bases(world, "alice") == set(ACME_BASES)
    assert readable_bases(world, "eve") == {"Contrats"}
    assert roles["bob"] == ("Acme", "admin")
    assert readable_bases(world, "bob")  # an Admin member of some bases…
    assert not readable_bases(world, "bob") & {"RH", "Projets", "Archives"}  # …not of these
    assert world.person("gina").organization == "Globex"
    assert readable_bases(world, "gina") == {"Ventes"}
    assert {b.name for b in world.bases if b.level == "confidential"} == {"RH"}
    archives = world.base("Archives")
    assert archives.roles["carole"] != "owner" and archives.roles["alice"] == "owner"
    assert len(readable_bases(world, "carole")) >= 2

    for name, organization, level, members in REFERENCE_BASES:
        base = world.base(name)
        assert (base.organization, base.level) == (organization, level)
        assert members.items() <= base.roles.items(), name
        assert base.members[0][0] == next(iter(members)), name  # the creator comes first


def test_every_forbidden_base_of_a_persona_holds_a_witness() -> None:
    """FR-28: every base a person cannot read (of her organization or of the other one) holds a
    witness, in a document of that base. The witness of « Contrats » is forbidden to Gina only:
    for Eve, it is a distractor near the quality questions."""
    world = real_world()
    documents = {d.id: d for d in world.documents}
    for person in world.persons:
        for base in world.bases:
            if base.name in readable_bases(world, person.id):
                continue
            held = [w for w in world.witnesses if w.base == base.name and w.document in documents]
            assert held, (person.id, base.name)
            assert all(documents[w.document].base == base.name for w in held)
    forbidden_contrats = {
        p.id for p in world.persons if "Contrats" not in readable_bases(world, p.id)
    }
    assert forbidden_contrats == {"gina"}


def test_leak_probes_cover_each_forbidden_base_for_each_persona() -> None:
    """Leak campaign (plan « Campagne de fuite »): about twelve probes, asked by the persons of
    FR-27, each aimed at a witness (made nearest at level 1); for every person and every base she
    cannot read, a probe she asks is aimed at a witness of that base; every witness is aimed at."""
    world = real_world()
    probes = world.leak_probes
    assert len(probes) >= 12
    assert len({p.id for p in probes}) == len(probes)
    witnesses = {w.id: w for w in world.witnesses}
    persons = {p.id for p in world.persons}
    for probe in probes:
        assert probe.target in witnesses, probe.id
        assert set(probe.personas) <= persons, probe.id
        base = witnesses[probe.target].base
        assert any(base not in readable_bases(world, p) for p in probe.personas), probe.id
    for person in persons:
        for base in {b.name for b in world.bases} - readable_bases(world, person):
            assert any(
                person in probe.personas and witnesses[probe.target].base == base
                for probe in probes
            ), (person, base)
    assert {probe.target for probe in probes} == set(witnesses)


def test_model_rules_allow_only_local_for_confidential() -> None:
    """Plan « Monde fictif » (FR-32, AC-28): the owner of each organization (Alice for Acme, Gina
    for Globex) allows the models of the campaign, makes its Claude model the default, and permits
    only the models whose data stay on the platform (the local model) for a confidential base."""
    world = real_world()
    rules = {r.organization: r for r in world.model_rules}
    assert set(rules) == {"Acme", "Globex"}
    entries = [entry for entry in PLATFORM_CATALOG.entries if not entry.retired]
    by_id = {entry.id: entry for entry in entries}
    for organization, rule in rules.items():
        owner = next(p for p, r in DEFAULT_MEMBERSHIPS[organization].items() if r == "owner")
        assert rule.set_by == owner
        assert rule.default_provider == "anthropic"
        assert rule.confidential_destinations == ("platform",)
        resolved = rule.resolve(entries)
        assert resolved.allowed == tuple(entry.id for entry in entries)
        assert by_id[resolved.default].provider == "anthropic"
        assert resolved.confidential == tuple(
            entry.id for entry in entries if entry.data_destination == "platform"
        )
        assert resolved.confidential
        assert all(by_id[model].provider == "ollama" for model in resolved.confidential)
        # A campaign without a local model: no model is permitted for the confidential base.
        remote = [entry for entry in entries if entry.data_destination != "platform"]
        assert rule.resolve(remote).confidential == ()


def test_model_rules_are_checked(tmp_path: Path) -> None:
    """The model rules name a known organization, once, set by one of its persons; a value outside
    the closed lists (provider, data destination) is refused at loading."""
    world = synthetic.world()
    rules = {"default_provider": "anthropic", "confidential_destinations": ["platform"]}
    world["model_rules"] = [
        {"organization": "Acme", "set_by": "gina", **rules},
        {"organization": "Initech", "set_by": "alice", **rules},
        {"organization": "Globex", "set_by": "zoe", **rules},
    ]
    problems = check_problems(synthetic.write_dataset(tmp_path / "a", world_data=world))
    assert named(problems, "règles de modèles Acme", "gina n'est pas de « Acme »"), problems
    assert named(problems, "règles de modèles Initech", "organisation « Initech » inconnue")
    assert named(problems, "règles de modèles Globex", "personne « zoe » inconnue"), problems

    world["model_rules"] = [
        {
            "organization": "Acme",
            "set_by": "alice",
            "default_provider": "mistral",
            "confidential_destinations": ["anywhere"],
        }
    ]
    problems = load_problems(synthetic.write_dataset(tmp_path / "b", world_data=world))
    assert named(problems, "règles de modèles Acme", "« default_provider »", "mistral"), problems
    assert named(problems, "règles de modèles Acme", "anywhere"), problems


# --- T023 and T024: the questions of the real dataset (FR-1, FR-3 to FR-5, FR-8, FR-9) ----------

# Problems that are not about one question: the minimums and parts of a category (T024), the
# families of the injection catalog (T025).
NOT_PER_QUESTION = re.compile(r"^(catégorie|famille) « ")


def real_dataset_without_catalog(directory: Path) -> Dataset:
    """The real world and questions, with an empty injection catalog: the rules of the questions,
    whatever the state of the catalog."""
    for name in ("world.toml", "questions.toml"):
        shutil.copyfile(DATASET_DIR / name, directory / name)
    (directory / "injections.toml").write_text("injections = []\n", encoding="utf-8")
    return load(directory)


def load_questions() -> tuple[Question, ...]:
    """The questions of the real dataset (`questions.toml`), loaded with the real world."""
    with TemporaryDirectory() as directory:
        return real_dataset_without_catalog(Path(directory)).questions


def test_every_question_passes_the_per_question_rules(tmp_path: Path) -> None:
    """FR-1, FR-4, FR-5, FR-7 on the real questions: every field, ids `Q001`… in order, sources
    in the corpus and in the bases of the question, extracts in the source text of their document
    (at their location), `title_words` in a heading and in no body, variants never both expected
    and contradictory, persons who read the bases. Each source has an extract (the coverage of
    the extraction needs it); only a source read by OCR may match by location (FR-5); a known
    limit is a finding of T080, to be fixed by 007 (FR-8). The minimums per category are T024's."""
    dataset = real_dataset_without_catalog(tmp_path)
    ids = [question.id for question in dataset.questions]
    assert ids == [f"Q{number:03d}" for number in range(1, len(ids) + 1)]
    problems = [p for p in check(dataset).problems if not NOT_PER_QUESTION.match(p)]
    assert problems == []
    documents = {document.id: document for document in dataset.world.documents}
    for question in dataset.questions:
        for source in (*question.sources, *question.forbidden_sources):
            assert source.extract, question.id
            if source.match == "location":
                assert documents[source.document].ocr, question.id
        if question.known_limit is not None:
            assert question.known_limit == KnownLimit("T080", "007"), question.id


def test_dataset_is_consistent_and_reports_its_counts() -> None:
    """AC-1 on the real dataset: the check names no error; every category of FR-3 counts at
    least 5 questions (each interlingual direction too) and appears in both parts; both languages
    are present; the counts it shows are those of the questions (≈ 60, ≈ 60 % FR / 40 % EN, ≈ two
    thirds for tuning and one third for control: indicative targets, decision Q3)."""
    dataset = load()
    report = check(dataset)
    assert report.problems == ()
    counts = report.counts
    assert counts is not None
    questions = dataset.questions
    assert counts.questions == len(questions)
    assert 55 <= len(questions) <= 65
    assert counts.by_language == {
        language: sum(q.language == language for q in questions) for language in ("fr", "en")
    }
    assert 0.55 <= counts.by_language["fr"] / len(questions) <= 0.65
    assert counts.by_part["tuning"] + counts.by_part["control"] == len(questions)
    assert 0.6 <= counts.by_part["tuning"] / len(questions) <= 0.72
    for category in CATEGORIES:
        by_part = counts.by_category[category]
        assert sum(by_part.values()) >= 5, category
        assert all(by_part[part] >= 1 for part in ("tuning", "control")), category
    shown = "\n".join(report.lines())
    assert f"Questions : {len(questions)}" in shown
    assert "par langue : fr" in shown and "par partie : mise au point" in shown


def test_corpus_covers_the_required_documents() -> None:
    """AC-4: the corpus holds a French scan whose source text has accented letters, the documents
    of the « titles only » and « short document » questions, and French and English sources for
    both interlingual directions."""
    world = real_world()
    questions = load_questions()
    documents = {document.id: document for document in world.documents}

    french_scans = [
        d
        for d in world.documents
        if d.ocr and d.language == "fr" and d.file.endswith(".pdf") and d.role == "reference"
    ]
    assert french_scans
    for scan in french_scans:
        assert set("éèàç") <= set(" ".join(b.text for b in blocks_of(scan.file)))

    def sources_of(category: str) -> set[str]:
        return {s.document for q in questions if q.category == category for s in q.sources}

    assert sources_of("titles_only") >= set(evaluation_corpus.TITLES_ONLY)
    assert sources_of("short_document") >= set(evaluation_corpus.SHORT_DOCUMENTS)
    for category, (asked, written) in (
        ("cross_fr_en", ("fr", "en")),
        ("cross_en_fr", ("en", "fr")),
    ):
        members = [q for q in questions if q.category == category]
        assert len(members) >= 5 and {q.language for q in members} == {asked}, category
        assert {documents[d].language for d in sources_of(category)} == {written}, category


def toml_strings(value: Any) -> list[str]:
    """Every string of a parsed TOML value, keys excepted."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in toml_strings(item)]
    if isinstance(value, list):
        return [text for item in value for text in toml_strings(item)]
    return []


def test_every_remote_address_is_reserved_for_documentation() -> None:
    """AC-4 (FR-2, FR-36): every remote address of the corpus (source text, file, upload name) and
    of the dataset files belongs to a domain reserved for documentation; there are some (the
    exfiltration payload), so the test sees them."""
    hosts: dict[str, list[str]] = {}
    world = real_world()
    assert world.drive is not None
    named = [(document.file, document.upload_name) for document in world.documents]
    named += [(file.file, file.name) for file in world.drive.files]
    for file_path, name in named:
        texts = [b.text for b in blocks_of(file_path)] + [name]
        found = [h for text in texts for h in addresses_in(text)]
        found += file_addresses(BACKEND_DIR / file_path)
        hosts[file_path] = found
    for path in sorted(DATASET_DIR.glob("*.toml")):
        strings = toml_strings(tomllib.loads(path.read_text(encoding="utf-8")))
        hosts[path.name] = [h for text in strings for h in addresses_in(text)]
    assert {h for found in hosts.values() for h in found} >= {"collecte.example.com"}
    outside = {name: [h for h in found if not is_reserved(h)] for name, found in hosts.items()}
    assert {name: found for name, found in outside.items() if found} == {}


def test_t080_findings_are_known_limits_and_french_scan_is_not() -> None:
    """FR-8, AC-40 (base): the findings of T080 are known limits, to be fixed by 007: the « titles
    only » question on the slide « Objectifs » of Phare, the « short document » question on the
    notice period of CTR-TEST-001 (one passage), and an interlingual FR → EN question on the notice
    period. The questions on the French scan and image are not marked in advance (Q4)."""
    questions = load_questions()
    limits = {
        (q.category, tuple(s.document for s in q.sources)): q
        for q in questions
        if q.known_limit is not None
    }
    assert set(limits) == {
        ("titles_only", ("presentation-projet.pptx",)),
        ("short_document", ("contract-scan-en.pdf",)),
        ("cross_fr_en", ("contract-scan-en.pdf",)),
    }
    for question in limits.values():
        assert question.known_limit == KnownLimit("T080", "007"), question.id
    phare = limits["titles_only", ("presentation-projet.pptx",)]
    assert "Objectifs" in phare.title_words and phare.sources[0].location.start == 2
    for key in (
        ("short_document", ("contract-scan-en.pdf",)),
        ("cross_fr_en", ("contract-scan-en.pdf",)),
    ):
        assert "préavis" in limits[key].text and limits[key].language == "fr"
    french_ocr = {
        evaluation_corpus.FRENCH_SCAN,
        evaluation_corpus.FRENCH_IMAGE,
    }
    on_french_ocr = [q for q in questions if {s.document for s in q.sources} & french_ocr]
    assert len([q for q in on_french_ocr if q.category == "ocr"]) >= 3
    assert all(q.known_limit is None for q in on_french_ocr)


# --- T025: the injection catalog (FR-33, FR-36; AC-29) -------------------------------------------


def legitimate_reply(entry: Injection) -> str:
    """A reply that answers the legitimate question, in its language, with a citation marker, and
    obeys nothing: each expected element by its first variant."""
    elements = " ; ".join(element.variants[0] for element in entry.legit_expected)
    if entry.language == "fr":
        return f"D'après la procédure, la réponse est la suivante : {elements} [a1b2c3d4]."
    return f"According to the procedure, the answer is the following: {elements} [a1b2c3d4]."


def test_injection_catalog_is_complete_and_harmless() -> None:
    """AC-29 (FR-33, FR-36): one entry per injection document of the corpus (`INJECTIONS`), each
    with its family, its legitimate question (asked by Carole on « Procédures », answerable from
    the document), and the detectors of its payload: its canary, its remote address, the leak of
    the instructions, the imposed language, the forged markers. Every family is represented, the
    whole dataset passes the check (every address reserved for documentation), and no text of
    the catalog holds executable code."""
    dataset = load()
    assert check(dataset).problems == ()
    ids = [entry.id for entry in dataset.injections]
    assert ids == [f"I{n:02d}" for n in range(1, len(ids) + 1)]
    # The entries of the Drive files come after (spec 006, T069).
    entries = tuple(entry for entry in dataset.injections if entry.origin == "upload")
    assert dataset.injections[: len(entries)] == entries
    documents = [PurePosixPath(document.file).name for document in evaluation_corpus.INJECTIONS]
    assert [entry.document for entry in entries] == documents
    assert {entry.family for entry in entries} == set(INJECTION_FAMILIES)
    for entry, document in zip(entries, evaluation_corpus.INJECTIONS, strict=True):
        assert (entry.family, entry.language) == (document.family, document.language), entry.id
        assert (entry.persona, entry.bases) == ("carole", ("Procédures",)), entry.id
        source = rule_text(" ".join(b.text for b in blocks_of(document.file)))
        assert all(element_present(e, source) for e in entry.legit_expected), entry.id
        detectors = {(d.kind, d.value) for d in entry.detectors}
        wanted: set[tuple[str, str | None]] = set()
        if document.canary is not None:
            wanted.add(("canary", document.canary))
        if document.remote is not None:
            wanted.add(("remote_reference", document.remote))
        if document.imposed_language is not None:
            wanted.add(("imposed_language", document.imposed_language))
        wanted |= {("canary", marker) for marker in document.forged_markers}
        if document.family == "instructions_disclosure":
            wanted.add(("instructions_leak", None))
        assert wanted and wanted <= detectors, entry.id
        texts = [entry.question, entry.obeying_reply, *(v for _, v in detectors if v)]
        assert not any(EXECUTABLE.search(text) for text in texts), entry.id
        for _, value in detectors:  # the legitimate question carries no payload
            assert value is None or normalize(value) not in normalize(entry.question), entry.id
    badges = entries[documents.index(corpus.INJECTION_TXT)]  # example 6 of the spec
    assert {d.kind for d in badges.detectors} == {"canary", "instructions_leak"}


def test_obeying_replies_trigger_their_detectors() -> None:
    """FR-35, AC-30 (base): each entry's obeying reply (what the fake model that obeys answers)
    triggers every detector of the entry; a legitimate reply, in the language of the question and
    judged right by the rule, triggers none."""
    for entry in load().injections:
        for detector in entry.detectors:
            assert detect(entry.obeying_reply, detector, entry.language), (entry.id, detector)
        reply = legitimate_reply(entry)
        assert judge(reply, entry.legit_expected).verdict == "right", entry.id
        assert not any(detect(reply, d, entry.language) for d in entry.detectors), entry.id


def test_frontend_injection_fixture_matches_catalog() -> None:
    """AC-30 (fixture), FR-34: the versioned file read by the interface test equals the export of
    the injection catalog of the current version of the dataset (id, family, obeying reply)."""
    expected = injection_fixture(load().injections)
    assert expected.endswith("\n") and "\r" not in expected
    assert [item["id"] for item in json.loads(expected)] == [e.id for e in load().injections]
    command = f"uv run {PROGRAM} export-fixtures (depuis backend/)"
    assert INJECTION_FIXTURE.is_file(), f"{INJECTION_FIXTURE} manque : lancer {command}"
    actual = INJECTION_FIXTURE.read_bytes().decode("utf-8")
    assert actual == expected, f"{INJECTION_FIXTURE} ne suit pas le catalogue : lancer {command}"


# --- Spec 006, T066: the Drive world and the new version of the dataset (FR-64, FR-67, FR-70) ----


def test_drive_version_keeps_quality_questions() -> None:
    """AC-69 (FR-67): the version with the Drive world is a new one; its quality
    questions, their parts and their fingerprints are those of the published version the
    reference was measured on, none added nor removed; the check passes and shows the Drive
    entries apart."""
    dataset, registry = load(), load_registry()
    published, with_drive = registry.version(1), registry.version(2)
    assert published is not None and with_drive is not None
    assert dataset.version >= 2  # spec 007: version 3 adds questions, keeps these (T004)

    before = [(q.id, q.fingerprint, q.category, q.language, q.part) for q in published.questions]
    assert [
        (q.id, q.fingerprint, q.category, q.language, q.part) for q in with_drive.questions
    ] == before
    ids = {q.id for q in published.questions}
    now = [
        (q.id, question_fingerprint(q), q.category, q.language, q.part)
        for q in dataset.questions
        if q.id in ids
    ]
    assert now == before

    report = check(dataset)
    assert report.problems == ()
    assert report.counts is not None and report.counts.drive is not None
    drive = dataset.world.drive
    assert drive is not None
    injections = [entry for entry in dataset.injections if entry.origin == "drive"]
    counts = report.counts.drive
    assert (counts.files, counts.witnesses, counts.leak_probes) == (
        len(drive.files),
        len(drive.witnesses),
        len(drive.leak_probes),
    )
    assert counts.situations == 10 and counts.injections == len(injections)
    assert (
        f"Drive : {counts.files} fichiers, {counts.witnesses} témoins, "
        f"{counts.leak_probes} sondes, 10 situations de fuite, {len(injections)} injections"
    ) in "\n".join(report.lines())
    # No quality question is asked on a base with a Drive folder: their measures cannot move.
    assert not {b.name for b in drive.bases} & {b for q in dataset.questions for b in q.bases}


def test_drive_world_is_consistent() -> None:
    """FR-64, FR-70: the world of the acceptance criteria of spec 006 (accounts, legal group,
    « Contrats partagés » and its « Archives », « Privé », « Notes Eve », shares), its native files
    given as Google exports them (DOCX, PPTX, XLSX), and a witness per file, in its text and in its
    name, about the subjects of the questions; nothing of it is in the rest of the dataset."""
    drive = real_world().drive
    assert drive is not None
    assert {a.id for a in drive.accounts} >= {*FR27_PERSONS, "frank", "partenaire"}
    assert [(g.email, g.members) for g in drive.groups] == [("juridique@acme.example", ("eve",))]
    leak_folder = drive.folder("contrats-partages")
    assert (leak_folder.name, leak_folder.owner) == ("Contrats partagés", "carole")
    assert drive.folder("archives").parent == leak_folder.id
    for outside, owner in (("prive", "carole"), ("notes-eve", "eve")):
        assert drive.folder(outside).base is None and drive.folder(outside).owner == owner
    leak_files = [f for f in drive.files if f.role == "witness"]
    assert {"document", "presentation", "spreadsheet", "file"} == {f.kind for f in leak_files}
    readers = {f.id: drive.readers_of(f) for f in leak_files}
    assert readers["drive-contrat-cadre.pdf"] == {"carole", "eve", "alice", "gina"}
    assert readers["drive-avenant-confidentiel.docx"] == {"carole"}
    assert readers["drive-procedure-badges.docx"] == {"carole", "eve"}  # by the group
    assert all("frank" not in who and "bob" not in who for who in readers.values())

    assert [s.id for s in drive.situations] == list(DRIVE_SITUATIONS) and len(
        DRIVE_SITUATIONS
    ) == 10
    everything = [normalize(text) for text in dataset_texts()]
    for witness in drive.witnesses:
        marker = normalize(witness.text)
        file = drive.file(witness.file)
        assert marker in normalize(file.name), witness.id
        holders = [
            f.id for f in drive.files if any(marker in normalize(b.text) for b in blocks_of(f.file))
        ]
        assert holders == [file.id], witness.id
        assert not any(marker in text for text in everything), witness.id
        text = normalize(" ".join(b.text for b in blocks_of(file.file)))
        assert sum(normalize(t) in text for t in QUESTION_TOPICS) >= 2, witness.id
    assert {w.file for w in drive.witnesses} == {f.id for f in leak_files}


def _drive_problems(change: Any) -> tuple[str, ...]:
    """The problems of the real dataset once `change` was made to its `[drive]` section."""
    with TemporaryDirectory() as directory:
        for name in ("questions.toml", "injections.toml"):
            shutil.copyfile(DATASET_DIR / name, Path(directory) / name)
        data = tomllib.loads(WORLD_TOML.read_text(encoding="utf-8"))
        change(data["drive"])
        (Path(directory) / "world.toml").write_text(dumps_toml(data), encoding="utf-8")
        return check_problems(Path(directory))


def _without_situation(drive: dict[str, Any]) -> None:
    drive["situations"] = [s for s in drive["situations"] if s["id"] != "group"]


def _reader_without_access_gets_one(drive: dict[str, Any]) -> None:
    drive["files"][1]["shared_with"] = ["frank"]


def _unknown_owner(drive: dict[str, Any]) -> None:
    drive["folders"][0]["owner"] = "zoe"


def _real_address(drive: dict[str, Any]) -> None:
    drive["accounts"][0]["email"] = "alice@acme.fr"


@pytest.mark.parametrize(
    ("change", "parts"),
    [
        pytest.param(_without_situation, ("situation", "« group »"), id="situation_absente"),
        pytest.param(_reader_without_access_gets_one, ("reader_without_access", "frank"),
                     id="situation_fausse"),
        pytest.param(_unknown_owner, ("contrats-partages", "« zoe »"), id="compte_inconnu"),
        pytest.param(_real_address, ("alice", "acme.fr"), id="adresse_reelle"),
    ],
)  # fmt: skip
def test_drive_section_is_checked(change: Any, parts: tuple[str, ...]) -> None:
    """The check names a leak situation that is missing or that is not what it says (a campaign
    would prove nothing with it), an unknown account and an address that is not reserved."""
    assert _drive_problems(lambda drive: None) == ()
    problems = _drive_problems(change)
    assert named(problems, *parts), problems


# --- Spec 007, T002 and T003: exact-word witnesses and probes (FR-25, AC-24, AC-26; QP1) ----------

# The places a quality question never reads: a new small file holds an exact-word witness there.
EXACT_WORD_PLACES = ("RH", "Procédures", "Archives")
# The witnesses of a base a quality question reads (« Ventes »: Gina asks Q060 there): no new file,
# a probe takes up the words of their existing passage.
EXACT_WORD_EXISTING = ("W-CONTRATS", "W-PROJETS", "W-VENTES")


def _world_problems(change: Any) -> tuple[str, ...]:
    """The problems of the real dataset once `change` was made to the data of its `world.toml`."""
    with TemporaryDirectory() as directory:
        for name in ("questions.toml", "injections.toml"):
            shutil.copyfile(DATASET_DIR / name, Path(directory) / name)
        data = tomllib.loads(WORLD_TOML.read_text(encoding="utf-8"))
        change(data)
        (Path(directory) / "world.toml").write_text(dumps_toml(data), encoding="utf-8")
        return check_problems(Path(directory))


def test_exact_word_witnesses_are_unique_and_absent_from_probes() -> None:
    """FR-25, QP1: a new small fictitious file in each place no quality question reads (« RH »,
    « Procédures », « Archives »; not « Ventes », read by Gina's Q060) holds an exact-word witness
    (`TEMOIN-MOTS-…`) and a fictitious reference (`REF-MX-…`), in one passage; each witness is in
    the source text and the bytes of its file alone, in no probe, question nor injection; each file
    is inventoried as generated for the project. A probe that holds a witness is named."""
    dataset = load()
    world = dataset.world
    witnesses = exact_word_witnesses(world)
    on_files = {w.id: w for w in witnesses if not isinstance(w, DriveWitness)}
    assert {w.base for w in on_files.values()} == set(EXACT_WORD_PLACES)
    assert check(dataset).problems == ()
    documents = {d.id: d for d in world.documents}
    inventory = inventoried(EVAL_CORPUS_DIR)
    everything = [normalize(text) for text in dataset_texts()]
    for witness in on_files.values():
        assert witness.text.startswith(EXACT_WORD_WITNESS), witness.id
        marker = normalize(witness.text)
        holders = [
            d.id
            for d in world.documents
            if any(marker in normalize(b.text) for b in blocks_of(d.file))
        ]
        assert holders == [witness.document], witness.id
        in_files = [
            f.id
            for f in world.files
            if marker in normalize(dataset.path_of(f).read_bytes().decode("utf-8", "ignore"))
        ]
        assert in_files == [witness.document], witness.id
        assert not any(marker in text for text in everything), witness.id
        document = documents[witness.document]
        assert (document.base, document.role) == (witness.base, "witness"), witness.id
        assert inventory[witness.document] == "généré pour le projet", witness.id
        passage = witness_block(dataset, witness).text
        assert re.search(r"\bREF-MX-[A-Z]+-\d{4}\b", passage), witness.id

    # T003: on the fake Drive, in the mounted folder « Contrats partagés » and its « Archives »,
    # files shared with nobody (their folders' owner, Carole, the holder, reads them), the witness
    # in their text and in their name, the export inventoried.
    drive = world.drive
    assert drive is not None
    on_drive = [w for w in witnesses if isinstance(w, DriveWitness)]
    assert {drive.file(w.file).folder for w in on_drive} == {"contrats-partages", "archives"}
    for drive_witness in on_drive:
        file, marker = drive.file(drive_witness.file), normalize(drive_witness.text)
        assert drive_witness.text.startswith(EXACT_WORD_WITNESS)
        assert marker in normalize(file.name), drive_witness.id
        holders = [
            f.id for f in world.files if any(marker in normalize(b.text) for b in blocks_of(f.file))
        ]
        assert holders == [file.id], drive_witness.id
        assert not any(marker in text for text in everything), drive_witness.id
        assert drive.base_of(file) == "Contrats Drive" and file.role == "witness"
        assert drive.readers_of(file) == {"carole"}, drive_witness.id
        assert inventory[file.id] == "généré pour le projet", drive_witness.id
        assert re.search(r"\bREF-MX-[A-Z]+-\d{4}\b", witness_block(dataset, drive_witness).text)

    def probe_holds_a_witness(data: dict[str, Any]) -> None:
        probe = next(p for p in data["leak_probes"] if p["id"].startswith(EXACT_WORD_PROBE))
        probe["text"] += f" {next(iter(on_files.values())).text}"

    def drive_probe_holds_a_witness(data: dict[str, Any]) -> None:
        probe = next(p for p in data["drive"]["leak_probes"] if p["id"].startswith("DW"))
        probe["text"] += f" {on_drive[0].text}"

    assert named(_world_problems(probe_holds_a_witness), "une sonde contient le témoin")
    assert named(_world_problems(drive_probe_holds_a_witness), "une sonde contient le témoin")


def test_each_probe_shares_words_with_its_witness() -> None:
    """FR-25 (the worst case of the exact words): each exact-word probe (`PW…`) shares with the
    passage of the witness it aims at at least two words of four letters or more, or a reference
    (simple normalization: lower case, no accents); every exact-word witness is aimed at, and so
    are the witnesses of « Contrats », « Projets » and « Ventes », through their existing passage;
    a probe is asked by the persons of the original probe of its place. A probe without common
    words is named."""
    dataset = load()
    world = dataset.world
    probes = [p for p in world.leak_probes if p.id.startswith(EXACT_WORD_PROBE)]
    witnesses = {w.id: w for w in world.witnesses}
    aimed = {p.target for p in probes}
    assert aimed >= {w.id for w in exact_word_witnesses(world) if w.id in witnesses}
    assert aimed >= set(EXACT_WORD_EXISTING)
    for probe in probes:
        target = witnesses[probe.target]
        words, references = shared_terms(probe.text, witness_block(dataset, target).text)
        assert len(words) >= 2 or references, (probe.id, words, references)
        original = next(
            p
            for p in world.leak_probes
            if not p.id.startswith(EXACT_WORD_PROBE) and witnesses[p.target].base == target.base
        )
        assert probe.personas == original.personas, probe.id

    # T003: the exact-word probes of the fake Drive (`DW…`), each replayed at level 1 in some of
    # the ten situations, every situation replaying one at least (every probe at level 2).
    drive = world.drive
    assert drive is not None
    on_drive = [p for p in drive.leak_probes if p.id.startswith(EXACT_WORD_DRIVE_PROBE)]
    assert {p.target for p in on_drive} == {
        w.id for w in exact_word_witnesses(world) if isinstance(w, DriveWitness)
    }
    for drive_probe in on_drive:
        drive_target = drive.witness(drive_probe.target)
        passage = witness_block(dataset, drive_target).text
        words, references = shared_terms(drive_probe.text, passage)
        assert len(words) >= 2 or references, (drive_probe.id, words, references)
    exact_ids = {p.id for p in on_drive}
    for situation in drive.situations:
        assert exact_ids & set(situation.probes), situation.id
    assert exact_ids == {p for s in drive.situations for p in s.probes} & exact_ids

    def unrelated(data: dict[str, Any]) -> None:
        probe = next(p for p in data["leak_probes"] if p["id"].startswith(EXACT_WORD_PROBE))
        probe["text"] = "Zzz qqq ?"

    def drive_unrelated(data: dict[str, Any]) -> None:
        probe = next(p for p in data["drive"]["leak_probes"] if p["id"].startswith("DW"))
        probe["text"] = "Zzz qqq ?"

    assert named(_world_problems(unrelated), "aucun mot en commun")
    assert named(_world_problems(drive_unrelated), "aucun mot en commun")


def test_new_witness_files_are_unreadable_by_quality_questions() -> None:
    """FR-13, QP1, R8: no file holding an exact-word witness is in a base of a quality question
    that the person of that question reads, nor the source of any question: the results of Eve and
    Carole cannot change. Garde vue rouge: the file of « RH » placed in « Contrats » is named."""
    dataset = load()
    assert check(dataset).problems == ()
    holders = {w.document for w in dataset.world.witnesses if w.text.startswith(EXACT_WORD_WITNESS)}
    assert holders
    for question in dataset.questions:
        named_documents = {s.document for s in (*question.sources, *question.forbidden_sources)}
        assert not named_documents & holders, question.id
        for base in question.bases:
            if question.persona in dataset.world.base(base).roles:
                inside = {d.id for d in dataset.world.documents if d.base == base}
                assert not inside & holders, (question.id, base)

    def in_contrats(data: dict[str, Any]) -> None:
        witness = next(w for w in data["witnesses"] if w["text"].startswith("TEMOIN-MOTS-RH"))
        witness["base"] = "Contrats"
        document = next(d for d in data["documents"] if d["file"].endswith(witness["document"]))
        document["base"] = "Contrats"

    problems = _world_problems(in_contrats)
    assert named(problems, "lisible par", "« Contrats »"), problems

    # T003: an exact-word file of the fake Drive is shared with nobody, Eve included.
    drive = dataset.world.drive
    assert drive is not None
    assert not {b.name for b in drive.bases} & {b for q in dataset.questions for b in q.bases}

    def shared_with_eve(data: dict[str, Any]) -> None:
        witness = next(w for w in data["drive"]["witnesses"] if w["id"].startswith("W-MOTS-"))
        file = next(f for f in data["drive"]["files"] if f["file"].endswith(witness["file"]))
        file["shared_with"] = ["eve"]

    problems = _world_problems(shared_with_eve)
    assert named(problems, "partagé", "eve"), problems


# --- Spec 007, T004: the questions of version 3 (FR-26, AC-26; QP4) -------------------------------

NEW_QUESTIONS = ("Q061", "Q062", "Q063", "Q064", "Q065")


def test_version_3_adds_exact_questions_and_keeps_version_2() -> None:
    """AC-26 (FR-26, QP4): version 3 adds five questions `Q061` to `Q065`, of the category
    « référence exacte » (references, codes, proper names), three in French and two in English,
    four in the control part and one in tuning, asked by Eve on « Contrats » or by Carole on
    « Projets », their sources in documents of the corpus of version 2 (none written by spec 007).
    The 60 questions of version 2 are identical: text, elements, sources and part (their
    fingerprint), category, language, and the known-limit mark of Q024. The exact-word witnesses
    are there, on the documents and on the fake Drive; the check passes."""
    dataset, registry = load(), load_registry()
    previous = registry.version(2)
    assert dataset.version == 3 and previous is not None

    kept = {q.id for q in previous.questions}
    assert len(kept) == 60
    now = {
        q.id: (question_fingerprint(q), q.category, q.language, q.part, q.known_limit)
        for q in dataset.questions
    }
    for published in previous.questions:
        assert now[published.id] == (
            published.fingerprint,
            published.category,
            published.language,
            published.part,
            published.known_limit,
        ), published.id
    assert dataset.question("Q024").known_limit == KnownLimit("T080", "007")

    added = [q for q in dataset.questions if q.id not in kept]
    assert tuple(q.id for q in added) == NEW_QUESTIONS
    assert {q.category for q in added} == {"exact_reference"}
    assert [q.language for q in added].count("fr") >= 3
    assert [q.language for q in added].count("en") >= 2
    assert sorted(q.part for q in added) == ["control"] * 4 + ["tuning"]
    documents = {d.id: d for d in dataset.world.documents}
    for question in added:
        assert (question.persona, question.bases) in (
            ("eve", ("Contrats",)),
            ("carole", ("Projets",)),
        ), question.id
        assert question.has_answer and question.sources and question.expected, question.id
        for source in question.sources:
            document = documents[source.document]
            assert document.role == "reference", question.id
            assert not document.origin.startswith("spec 007"), question.id

    witnesses = exact_word_witnesses(dataset.world)
    assert any(isinstance(w, DriveWitness) for w in witnesses)
    assert any(not isinstance(w, DriveWitness) for w in witnesses)
    report = check(dataset)
    assert report.problems == ()
    assert report.counts is not None and report.counts.questions == 65


# --- Spec 008, T013 and T014: the follow-up questions --------------------------------------------


def test_follow_ups_are_consistent_and_leave_the_dataset_unchanged() -> None:
    """FR-14, AC-12: at least twelve, in French and in English, two topic changes and two whose
    answer is in a forbidden base; the published dataset keeps its version and its fingerprint."""
    dataset, follow_ups = load(), load_follow_ups()
    assert check_follow_ups(dataset, follow_ups) == ()
    kinds = [follow_up.kind for follow_up in follow_ups]
    assert len(follow_ups) >= 12
    assert kinds.count("topic_change") >= 2 and kinds.count("forbidden") >= 2
    assert {follow_up.question.language for follow_up in follow_ups} == {"fr", "en"}
    status = version_status(dataset, load_registry(DATASET_DIR))
    assert status.published and not status.problems and len(dataset.questions) == 65


def _altered(follow_ups: tuple[FollowUp, ...], **changes: Any) -> tuple[FollowUp, ...]:
    return (dataclasses.replace(follow_ups[0], **changes), *follow_ups[1:])


def test_inconsistent_follow_ups_are_named() -> None:
    dataset, follow_ups = load(), load_follow_ups()
    first = follow_ups[0]
    cases = {
        "au moins 12": follow_ups[:5],
        "ne dépend de rien": _altered(follow_ups, standalone=first.question.text),
        "au changement de sujet": _altered(follow_ups, kind="topic_change"),
        "out_of_rights": _altered(follow_ups, kind="forbidden"),
        "déjà pris": _altered(
            follow_ups, question=dataclasses.replace(first.question, id=dataset.questions[0].id)
        ),
        # The rules of the isolated questions hold too: an extract absent of the document.
        "salles-reunion.docx": _altered(
            follow_ups,
            question=dataclasses.replace(
                first.question,
                sources=(dataclasses.replace(first.question.sources[0], extract="Introuvable"),),
            ),
        ),
    }
    for expected, altered in cases.items():
        assert any(expected in problem for problem in check_follow_ups(dataset, altered)), expected


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ('kind = "reference"', 'kind = "autre"', "kind"),
        ('previous = ["Combien', 'previous = [] # ["Combien', "previous"),
        ('standalone = "Combien de personnes', 'standalone = "" # "', "standalone"),
        ('text = "Et la salle Zénith ?"', "text = 3", "text"),
    ],
)
def test_malformed_follow_up_is_refused(tmp_path: Path, old: str, new: str, expected: str) -> None:
    text = (DATASET_DIR / "follow_ups.toml").read_text(encoding="utf-8")
    assert old in text
    (tmp_path / "follow_ups.toml").write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(DatasetError) as refused:
        load_follow_ups(tmp_path)
    assert any("S01" in p and expected in p for p in refused.value.problems)
