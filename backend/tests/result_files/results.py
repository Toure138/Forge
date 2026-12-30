"""A result with every kind of content, and its blocks (spec 036)."""

from app.result_files.content import Content, Source, read
from app.schemas.answer_blocks import AnswerBlock
from app.schemas.search import Citation
from app.services.answer_blocks import blocks_of
from tests.services.test_answer_blocks import citations as cited

SALES = "Ventes : 3A 1 200 € et 800 € ; 3B \u2212300 € et 450 €"
MONTHS = "janvier 2026 : 10 ; février 2026 : 25 ; mars 2026 : 40"
TEXT = """\
# Bilan des ventes

Le **total** progresse *nettement* [1], voir [le site](https://exemple.test/a) et `code`.

## Points

- Premier point [1]
  - Détail
- Deuxième point

1. Un
2. Deux

> Une citation

## Chiffres

| Classe | Ventes | Retours |
| --- | --- | --- |
| 3A | 1 200 € [1] | 800 € [1] |
| 3B | \u2212300 € [1] | 450 € [1] |

| Mois | Dossiers |
| --- | --- |
| janvier 2026 | 10 [2] |
| février 2026 | 25 [2] |
| mars 2026 | 40 [2] |

### Formule et code

$$
a = b
$$

```
x = 1
    y = 2
```

---

Fin.
"""


def citations() -> list[Citation]:
    return cited(SALES, MONTHS)


def charts(text: str = TEXT) -> list[AnswerBlock]:
    return blocks_of(text, citations(), "answered", False)


def content(text: str = TEXT, title: str = "Bilan", **more: object) -> Content:
    given: dict[str, object] = {
        "sources": (Source(1, "Ventes.pdf"), Source(2, "Dossiers.xlsx")),
        **more,
    }
    return Content(title, read(text, {1, 2}), **given)  # type: ignore[arg-type]


ARABIC = """\
## العقود

المبلغ **الإجمالي** هو 500 يورو [1].

- بند أول
- بند ثان

| الاسم | المبلغ |
| --- | --- |
| شمال | 500 |
"""
# A deck of long points, then a table of 40 rows.
LONG = (
    "# Présentation\n\n## Des points longs\n\n"
    + "\n".join(f"- Point {n} " + "avec des mots assez longs " * 6 + "[1]" for n in range(9))
    + "\n\n## Un long tableau\n\n| Classe | Élèves | Remarque |\n| --- | --- | --- |\n"
    + "\n".join(f"| 3{n} | {n * 3} | {'une remarque ' * (n % 5 + 1)} [2] |" for n in range(40))
)
TRAPS = (
    "## Piège\n\n<script>alert(1)</script> [un lien](https://loin.test/x) "
    "![image](https://loin.test/y.png) =cmd|' /C calc'!A0\n\n"
    "- [ ] <a href='javascript:x()'>clic</a> ca\u200bché\u202e\n\n"
    "| A | B |\n| --- | --- |\n| =HYPERLINK(1) | <w:altChunk/> |\n\n"
    "```\nPAGE \\* MERGEFORMAT \u202e\n```"
)
WIDE = (
    "## Large\n\n|"
    + "|".join(f" Colonne {n} " for n in range(30))
    + "|\n|"
    + " --- |" * 30
    + "\n|"
    + "|".join(f" valeur {n} " for n in range(30))
    + "|"
)
