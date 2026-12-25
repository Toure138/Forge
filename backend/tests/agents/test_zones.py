"""The reader of codes and formulas (spec 025, T001; plan P3; FR-19, FR-22, AC-11, AC-13).

The same rule is written twice: `app/agents/rag/zones.py` here, `zones.ts` in the interface. Both
must pass `frontend/src/features/answer/zones.cases.json`, read as it is by pytest and by vitest:

    [{"name": "code in a sentence", "parts": [["text", "a "], ["code", "`b`"], ["text", " c"]]}]

- a list of cases, each with a `name`, to find it, and its `parts`: `[kind, piece]`, in order;
- the pieces joined together are the text to read; no piece is empty;
- `kind`: `text` (outside), `block` (from its first mark), `code` (in a sentence) or `formula`.
  Two `text` never follow each other; two zones may.

Only texts are compared, never positions: Python counts characters, JavaScript UTF-16 units.

The cases named « short … » are drawn at random, always the same, and read by this reader: they
prove that both readers agree, the others that they are right. When the rule changes, change the
written cases by hand, then: `python -m tests.agents.test_zones`, and read what changed.
"""

import json
import random
import time
from pathlib import Path
from typing import Any

import pytest

from app.agents.rag.zones import read_zones

CASES = Path(__file__).parents[3] / "frontend" / "src" / "features" / "answer" / "zones.cases.json"
SHORT = "short "

FRAGMENTS = (
    *("`", "``", "```", "```py", "~~~", "$", "$", "$$", "\\", "\\[", "\\]", "\\(", "\\)"),
    *("\n", "\n", "\r\n", "\r", "\n\n", " ", "\t", "- ", "2. ", "> "),
    *("[1]", "x", "x^2", "5", "é", "\u00a0", "😀"),
)


def parts_of(text: str) -> list[list[str]]:
    parts, at = [], 0
    for zone in read_zones(text):
        parts += [["text", text[at : zone.start]], [zone.kind, text[zone.start : zone.end]]]
        at = zone.end
    return [part for part in [*parts, ["text", text[at:]]] if part[1]]


def read_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = json.loads(CASES.read_bytes())
    return cases


def text_of(case: dict[str, Any]) -> str:
    return "".join(piece for _, piece in case["parts"])


def short_texts(count: int = 400) -> list[str]:
    drawn, texts = random.Random(25), dict[str, None]()
    while len(texts) < count:
        text = "".join(drawn.choices(FRAGMENTS, k=drawn.randint(3, 9)))
        if len(texts) % 4 == 0 or read_zones(text):  # most of them hold something
            texts.setdefault(text)
    return list(texts)


def test_shared_cases() -> None:
    """FR-22: what the interface reads too. All of them at once: the wrong ones are listed."""
    cases = read_cases()
    wrong = {c["name"]: parts_of(text_of(c)) for c in cases if parts_of(text_of(c)) != c["parts"]}
    assert wrong == {}
    assert len({case["name"] for case in cases}) == len(cases)
    short = [text_of(case) for case in cases if case["name"].startswith(SHORT)]
    assert short == short_texts()


@pytest.mark.parametrize(
    "text",
    [
        "entre 5 $ et 10 $",
        "$5 and $10",
        "5$ ou 10$",
        "5$/mois à 10$",
        "5\u00a0$ et 10\u202f$",
        "US$5 et US$10_000",
        "($5_000/$6_000)",
        "de $5_000 à $6_000",
        "$a+b$",
        "un prix de $12$",
        "Le Zinc ($$), la Table ($$)",
        "| Zinc | $$ |\n| Table | $$ |",
        "- $$ : Le Zinc\n- $$ : La Table",
    ],
)
def test_amounts_are_not_formulas(text: str) -> None:
    """FR-19, AC-11."""
    assert read_zones(text) == []


@pytest.mark.parametrize(
    "repeated",
    [
        *("`", "` ", "`a``", "`\n\n", "``` ", "```\n", "```a\n", "> ", "- ", "- `", "1. ", "~~~\n"),
        *("$", "$ ", "$x", "$x^2 ", "$$", "$$ ", "$$x ", "$$\n", "\\$", "\\$$", "$\\$"),
        *("\\", "\\[", "\\[ ", "\\(\\[", "\\\\]", "\\( `", "[", "\n", "\r", " ", " \n", "\t"),
    ],
)
def test_hostile_text_is_linear(repeated: str) -> None:
    """AC-13: 100 000 characters. A text whose time explodes takes minutes; the limit is wide."""
    text = (repeated * 100_000)[:100_000]
    # The runs of each length once, then what never closes.
    runs = " ".join("`" * n for n in range(1, 400))
    # A long start of line, asked for by each formula of the line.
    quoted = "> " * 25_000 + text[:50_000]
    for hostile in (text, text + "`", "x" + text + "$$", runs + text, quoted):
        started = time.perf_counter()
        read_zones(hostile)
        assert time.perf_counter() - started < 3


def write_short_cases() -> None:
    """The short cases of the file, read again; the written ones stay."""
    cases = [case for case in read_cases() if not case["name"].startswith(SHORT)]
    cases += [
        {"name": f"{SHORT}{n:03}", "parts": parts_of(text)}
        for n, text in enumerate(short_texts(), 1)
    ]
    lines = ",\n".join("  " + json.dumps(case, ensure_ascii=False) for case in cases)
    CASES.write_bytes(f"[\n{lines}\n]\n".encode())


if __name__ == "__main__":
    write_short_cases()
