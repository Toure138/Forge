"""From a text to its blocks (spec 036, T001; FR-2, FR-9)."""

from app.result_files.content import (
    Code,
    Heading,
    Item,
    Paragraph,
    Rule,
    TableBlock,
    is_right_to_left,
    numbers_of,
    plain,
    read,
    seen,
    without_markers,
)
from app.result_files.names import file_name
from tests.result_files.results import TEXT


def test_every_kind_of_block_is_read() -> None:
    blocks = read(TEXT, {1, 2})
    assert [type(block) for block in blocks] == [
        *(Heading, Paragraph, Heading, Item, Item, Item, Item, Item, Paragraph, Heading),
        *(TableBlock, TableBlock, Heading, Paragraph, Code, Rule, Paragraph),
    ]
    first = blocks[1]
    assert isinstance(first, Paragraph)
    assert plain(first.runs) == (
        "Le total progresse nettement [1], voir le site (https://exemple.test/a) et code."
    )
    assert [run.text for run in first.runs if run.bold] == ["total"]
    assert [run.text for run in first.runs if run.italic] == ["nettement"]
    assert [run.text for run in first.runs if run.mono] == ["code"]
    assert numbers_of(first.runs) == {1}
    items = [(plain(b.runs), b.level, b.number) for b in blocks if isinstance(b, Item)]
    assert items == [
        ("Premier point [1]", 0, None),
        ("Détail", 1, None),
        ("Deuxième point", 0, None),
        ("Un", 0, 1),
        ("Deux", 0, 2),
    ]
    quote, formula = blocks[8], blocks[13]
    assert isinstance(quote, Paragraph) and quote.quote
    assert isinstance(formula, Paragraph) and plain(formula.runs) == "$$\na = b\n$$"
    code = blocks[14]
    assert isinstance(code, Code) and code.text == "x = 1\n    y = 2"


def test_a_table_knows_its_line_even_after_a_formula_of_several_lines() -> None:
    text = "$$\na\n\nb\n$$\n\n| A | B |\n| - | - |\n| x | [3] 1 [1] |"
    table = next(block for block in read(text, {1}) if isinstance(block, TableBlock))
    assert text.split("\n")[table.line - 1] == "| A | B |"
    assert plain(table.rows[0][1]) == "[3] 1 [1]" and numbers_of(table.rows[0][1]) == {1}
    assert plain(without_markers(table.rows[0][1])) == "[3] 1"


def test_nothing_hidden_nor_active_goes_through() -> None:
    """What cannot be seen is left out of a text, named in a code; HTML is a text, an image its
    alternative text."""
    text = (
        "<script>x()</script> ![une image](https://loin.test/x.png) a\u202eb\U000e0041c\n\n"
        "```\nd\u202e\n```"
    )
    paragraph, code = read(text, set())
    assert isinstance(paragraph, Paragraph) and isinstance(code, Code)
    assert plain(paragraph.runs) == "<script>x()</script> une image abc"
    assert code.text == "dU+202E"
    assert seen("ن\u200cب\x00\x0b\ud800") == "ن\u200cب"


def test_the_direction_is_that_of_the_first_letter() -> None:
    assert is_right_to_left("1. العقد Nord") and not is_right_to_left("Nord العقد")
    assert not is_right_to_left("12 %")


def test_a_title_gives_a_safe_name() -> None:
    """AC-6."""
    assert file_name("Bilan 2026", "docx") == "Bilan 2026.docx"
    assert file_name('..\\../a:b*?"<>|\u202e.exe', "docx") == "a b .exe.docx"
    assert file_name(" ... ", "pptx") == "Résultat.pptx"
    assert file_name("CON", "docx") == "Résultat CON.docx"
    assert len(file_name("é" * 500, "docx")) == 125
