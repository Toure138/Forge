"""The follow-up questions of the evaluation (spec 008, T013, T014; FR-14, FR-16).

`dataset/follow_ups.toml` holds, for each one, the fields of a question (`dataset.Question`), the
questions asked before it in the same conversation, its text made to stand on its own, and its
kind. It is a file of its own, with its own fingerprint: the isolated questions, their published
version, the floors of spec 011 and the comparison with the reference are those of before.

`load_follow_ups` refuses a malformed file like `dataset.load`; `check_follow_ups` applies the
rules of the questions (sources present in the corpus, rights of the persona…) and those of FR-14.
"""

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final, Literal, get_args

from app.agents.rag.queries import same_query, search_query
from tests.evaluations.consistency import question_problems
from tests.evaluations.dataset import (
    DATASET_DIR,
    Dataset,
    DatasetError,
    Question,
    parse_question,
    read_entries,
    sha256_json,
)
from tests.evaluations.matching import LANGUAGES
from tests.evaluations.sources import SOURCES, SourceRegistry

FOLLOW_UPS_FILE: Final = "follow_ups.toml"
FollowUpKind = Literal["reference", "topic_change", "forbidden"]
KINDS: Final[tuple[FollowUpKind, ...]] = get_args(FollowUpKind)
MIN_FOLLOW_UPS: Final = 12  # FR-14
MIN_PER_KIND: Final[Mapping[FollowUpKind, int]] = {"topic_change": 2, "forbidden": 2}


@dataclass(frozen=True)
class FollowUp:
    question: Question
    kind: FollowUpKind
    previous: tuple[str, ...]
    standalone: str

    @property
    def id(self) -> str:
        return self.question.id


def _follow_up(problems: list[str], number: int, table: Mapping[str, Any]) -> FollowUp | None:
    extra = ("kind", "previous", "standalone")
    question = parse_question(
        problems, number, {k: v for k, v in table.items() if k not in extra}, FOLLOW_UPS_FILE
    )
    where = f"{FOLLOW_UPS_FILE} : {table.get('id', f'n° {number}')}"
    kind, previous, standalone = (table.get(name) for name in extra)
    known = len(problems)
    if kind not in KINDS:
        problems.append(f"{where} : « kind » vaut {', '.join(KINDS)}, pas {kind!r}")
    if (
        not isinstance(previous, list)
        or not previous
        or not all(isinstance(text, str) and text.strip() for text in previous)
    ):
        problems.append(f"{where} : « previous » : au moins une question posée avant")
    if not isinstance(standalone, str) or search_query(standalone) != standalone:
        problems.append(f"{where} : « standalone » : une question d'une ligne, sans guillemets")
    if question is None or len(problems) > known:
        return None
    assert isinstance(previous, list) and isinstance(standalone, str)
    return FollowUp(question, kind, tuple(previous), standalone)  # type: ignore[arg-type]


def load_follow_ups(directory: Path = DATASET_DIR) -> tuple[FollowUp, ...]:
    """The follow-ups of `directory`; `DatasetError` names every problem of the file."""
    problems: list[str] = []
    found = read_entries(problems, directory, FOLLOW_UPS_FILE, "follow_ups", _follow_up)
    if problems:
        raise DatasetError(problems)
    return found


def follow_ups_fingerprint(follow_ups: tuple[FollowUp, ...]) -> str:
    return sha256_json([asdict(follow_up) for follow_up in follow_ups])


def check_follow_ups(
    dataset: Dataset, follow_ups: tuple[FollowUp, ...], *, sources: SourceRegistry = SOURCES
) -> tuple[str, ...]:
    """What is wrong with `follow_ups` against the world and the corpus of `dataset` (FR-14)."""
    where = FOLLOW_UPS_FILE
    problems = question_problems(
        dataset, [follow_up.question for follow_up in follow_ups], where, sources=sources
    )
    if len(follow_ups) < MIN_FOLLOW_UPS:
        problems.append(f"{where} : {len(follow_ups)} questions, au moins {MIN_FOLLOW_UPS}")
    for kind, minimum in MIN_PER_KIND.items():
        count = sum(follow_up.kind == kind for follow_up in follow_ups)
        if count < minimum:
            problems.append(f"{where} : {count} questions « {kind} », au moins {minimum}")
    problems += [
        f"{where} : aucune question en « {language} »"
        for language in sorted(LANGUAGES)
        if not any(follow_up.question.language == language for follow_up in follow_ups)
    ]
    taken = {question.id for question in dataset.questions}
    for follow_up in follow_ups:
        place = f"{where} : {follow_up.id}"
        same = same_query(follow_up.standalone, follow_up.question.text)
        if follow_up.id in taken:
            problems.append(f"{place} : identifiant déjà pris par une question isolée")
        if follow_up.kind == "reference" and same:
            problems.append(f"{place} : elle se comprend seule, elle ne dépend de rien")
        if follow_up.kind == "topic_change" and not same:
            problems.append(f"{place} : au changement de sujet, la question se comprend seule")
        if (follow_up.kind == "forbidden") != (follow_up.question.category == "out_of_rights"):
            problems.append(f"{place} : « forbidden » va avec la catégorie « out_of_rights »")
    return tuple(problems)
