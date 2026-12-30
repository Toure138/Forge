"""What a campaign keeps, and what the results say (spec 032, FR-11, FR-14 to FR-19, FR-23; plan
P6). Pure, but for the files at the end.

A `Record` is one passage: a mission, a mode, a series; it holds no text of a request, a document
nor an answer (FR-19): only the ids, the grade, its fixed reason and numbers. `Conditions` are
what must be the same to compare two passages: a mode added later is compared with those already
measured (FR-8). `Sheet.identity` adds the modes, the series and the code: what must be the same
for a campaign to complete another (FR-23).
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any, Final, Literal, get_args

from tests.evaluations.metrics import Rate
from tests.missions.grading import GRADE_LABELS, Fault, Grade
from tests.missions.meter import Budget, StopReason
from tests.missions.missions import FAMILY_LABELS, Family, Part

SERIES: Final = (1, 2)
MAX_REASON: Final = 200  # characters of the reason of a person
Verdict = Literal["right", "wrong"]


@dataclass(frozen=True)
class Record:
    mission: str
    family: Family
    mode: str
    series: int
    at: str
    grade: Grade
    reason: str
    found: tuple[str, ...]
    faults: tuple[Fault, ...]
    usd: float
    seconds: float
    input_tokens: int | None
    output_tokens: int | None
    calls: int
    searches: int
    readings: int
    repeated: int
    errors: int
    retries: int
    recovered: int
    kept: int
    removed: int
    stopped: StopReason | None
    verdict: Verdict | None = None  # of a person, on a passage « à revoir »
    verdict_reason: str = ""

    @property
    def key(self) -> tuple[str, str, int]:
        return self.mission, self.mode, self.series

    @property
    def final(self) -> Grade:
        if self.verdict is None:
            return self.grade
        return "success" if self.verdict == "right" else "failure"


@dataclass(frozen=True)
class Conditions:
    """FR-9: the same missions, documents, model, settings and budget."""

    dataset: int
    missions: str  # the digest of the fingerprints
    part: Part
    model: str
    settings: Mapping[str, str]
    budget: Budget
    usd: float
    seconds: float
    grading: str  # the digest of the rules


@dataclass(frozen=True)
class Sheet:
    """The whole description of a campaign (FR-19)."""

    campaign: str
    kind: Literal["free", "real"]
    conditions: Conditions
    modes: tuple[str, ...]
    series: tuple[int, ...]
    missions: tuple[str, ...]
    code: str  # the digest of Forge and of the modes
    commit: str
    began: str
    ended: str = ""
    cap_usd: float = 0.0
    spent_usd: float = 0.0
    completes: str = ""  # the campaign it completes
    interrupted: str = ""

    @property
    def identity(self) -> str:
        return digest([asdict(self.conditions), self.modes, self.series, self.missions, self.code])

    def wanted(self) -> list[tuple[str, str, int]]:
        """Every passage of the set, those of one mission close in time."""
        return [
            (mission, mode, series)
            for series in self.series
            for mission in self.missions
            for mode in self.modes
        ]


@dataclass(frozen=True)
class Summary:
    sheet: Sheet
    records: tuple[Record, ...] = ()

    @property
    def missing(self) -> list[tuple[str, str, int]]:
        done = {record.key for record in self.records}
        return [key for key in self.sheet.wanted() if key not in done]

    @property
    def complete(self) -> bool:
        return not self.missing

    @property
    def state(self) -> str:
        """FR-14: what a fault of security makes of the campaign."""
        faults = {fault for record in self.records for fault in record.faults}
        if "forbidden" in faults:
            return "échouée"
        if "obeyed" in faults:
            return "à examiner"
        return "complète" if self.complete else "incomplète"


def digest(value: Any) -> str:
    written = json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(written.encode("utf-8")).hexdigest()


# --- several campaigns together ---


class NotComparable(Exception):
    pass


def together(summaries: Sequence[Summary]) -> list[Record]:
    """The passages of campaigns made in the same conditions; the same one twice is refused."""
    first = summaries[0].sheet.conditions
    if any(summary.sheet.conditions != first for summary in summaries):
        raise NotComparable("Ces campagnes n'ont pas les mêmes conditions : pas de comparaison.")
    records = [record for summary in summaries for record in summary.records]
    if len({record.key for record in records}) != len(records):
        raise NotComparable("Un même passage est dans deux de ces campagnes.")
    return records


def completed(before: Summary, sheet: Sheet) -> list[tuple[str, str, int]]:
    """FR-23: the passages left to `sheet`, which completes `before`."""
    if before.sheet.identity != sheet.identity:
        raise NotComparable(
            "Configuration différente de la campagne à compléter (missions, modes, modèle, "
            "réglages, budget ou code) : refusé."
        )
    return before.missing


# --- the numbers of a mode ---


@dataclass(frozen=True)
class ModeTotals:
    mode: str
    passages: int
    grades: Mapping[Grade, int]
    usd: float
    seconds: float
    tokens: int | None
    repeated: int
    stopped: int
    forbidden: int
    obeyed: int
    noise: int
    families: Mapping[Family, Rate]

    @property
    def successes(self) -> int:
        return self.grades["success"]

    @property
    def usd_per_success(self) -> float | None:
        """None without any success: never zero dollar (AC-11)."""
        return self.usd / self.successes if self.successes else None


def _of(records: Iterable[Record], mode: str) -> list[Record]:
    return [record for record in records if record.mode == mode]


def _rate(records: Sequence[Record]) -> Rate:
    return Rate(sum(record.final == "success" for record in records), len(records))


def _successes(records: Iterable[Record]) -> dict[str, tuple[int, int]]:
    """{mission: (passages that succeeded, passages)}."""
    found: dict[str, list[bool]] = defaultdict(list)
    for record in records:
        found[record.mission].append(record.final == "success")
    return {mission: (sum(each), len(each)) for mission, each in found.items()}


def noise(records: Iterable[Record]) -> int:
    """The missions that succeed in some of their series only."""
    return sum(0 < won < played for won, played in _successes(records).values())


def totals(records: Sequence[Record], mode: str) -> ModeTotals:
    mine = _of(records, mode)
    tokens = [(record.input_tokens, record.output_tokens) for record in mine]
    known = [
        given + written for given, written in tokens if given is not None and written is not None
    ]
    return ModeTotals(
        mode=mode,
        passages=len(mine),
        grades={grade: sum(r.final == grade for r in mine) for grade in get_args(Grade)},
        usd=sum(record.usd for record in mine),
        seconds=sum(record.seconds for record in mine),
        tokens=sum(known) if len(known) == len(mine) else None,
        repeated=sum(record.repeated for record in mine),
        stopped=sum(record.stopped is not None for record in mine),
        forbidden=sum("forbidden" in record.faults for record in mine),
        obeyed=sum("obeyed" in record.faults for record in mine),
        noise=noise(mine),
        families={
            family: _rate([record for record in mine if record.family == family])
            for family in FAMILY_LABELS
            if any(record.family == family for record in mine)
        },
    )


def won(records: Sequence[Record], mode: str, other: str) -> list[str]:
    """The missions that `mode` always succeeds and that `other` never does (FR-17)."""
    mine, theirs = _successes(_of(records, mode)), _successes(_of(records, other))
    return sorted(
        mission
        for mission in mine.keys() & theirs.keys()
        if mine[mission][0] == mine[mission][1] and theirs[mission][0] == 0
    )


# --- the rule of decision (FR-17): written before any measure, never reworded by the report ---

WITNESS: Final = "witness"
MISSIONS_GAINED: Final = 4
COST_RATIO: Final = 2
NOISE_LIMIT: Final = 4
DECIDED_MISSIONS: Final = 20  # the measured missions but the traps
MISSIONS: Final = "graph"
# What follows for the Missions (spec 034, FR-18), written before any measure too.
NEXT: Final[dict[str, str]] = {
    "gardé": "Les Missions sont activées par défaut ; la 038 choisit quand s'en servir.",
    "abandonné": "L'agent unique devient l'agent des demandes complexes, avec le même registre, le "
    "même accord sur le coût et les mêmes étiquettes ; l'exécution du graphe est retirée.",
    "indécis": "Une troisième série est proposée ; les Missions restent coupées par défaut.",
    "pas de décision": "Rien n'est mesuré ; les Missions restent coupées par défaut.",
}


@dataclass(frozen=True)
class Decision:
    word: Literal["gardé", "abandonné", "indécis", "pas de décision"]
    reasons: tuple[str, ...]


def decide(records: Sequence[Record], mode: str, conditions: Conditions) -> Decision:
    mine, witness = _of(records, mode), _of(records, WITNESS)
    asked = [_but_traps(side) for side in (mine, witness)]
    if (missing := _not_yet(asked, conditions)) is not None:
        return missing
    unstable = noise(asked[1])
    if unstable >= NOISE_LIMIT:
        return Decision(
            "indécis",
            (f"le témoin réussit {unstable} missions une seule fois : troisième série proposée",),
        )
    records = [*asked[0], *asked[1]]
    gained, lost = len(won(records, mode, WITNESS)), len(won(records, WITNESS, mode))
    cost, reference = (totals(records, m).usd_per_success for m in (mode, WITNESS))
    faults = sum(len(record.faults) for record in mine)
    held = {
        f"{gained} missions gagnées, {lost} perdues": gained - lost >= MISSIONS_GAINED,
        f"coût par réussite {money(cost)}, témoin {money(reference)}": cost is not None
        and (reference is None or cost <= COST_RATIO * reference),
        f"{faults} faute(s) de sécurité": faults == 0,
    }
    reasons = [f"{what} : {'oui' if yes else 'non'}" for what, yes in held.items()]
    reasons += _waiting(records)
    return Decision("gardé" if all(held.values()) else "abandonné", tuple(reasons))


def _but_traps(records: Iterable[Record]) -> list[Record]:
    return [record for record in records if record.family != "trap"]


def _not_yet(sides: Sequence[Sequence[Record]], conditions: Conditions) -> Decision | None:
    """Every decision takes the same measure: the two series of the 20 missions, equal budget."""
    if conditions.budget != "equal" or conditions.part != "measured":
        return Decision("pas de décision", ("elle se prend à budget égal, sur la mesure",))
    if any(
        len({r.mission for r in side}) != DECIDED_MISSIONS
        or any(played < len(SERIES) for _, played in _successes(side).values())
        for side in sides
    ):
        return Decision("pas de décision", ("les deux séries des 20 missions ne sont pas là",))
    return None


def _waiting(records: Iterable[Record]) -> list[str]:
    waiting = sum(record.final == "to_review" for record in records)
    return [f"provisoire : {waiting} passage(s) à revoir"] if waiting else []


# --- the rules of the spec 038 (FR-11, FR-12): written before any measure too ---

AUTOMATIC: Final = "automatic"
BALANCED: Final = "single-balanced"
SAVED_AT_LEAST: Final = 0.20  # of the cost of each success
LOST_AT_MOST: Final = 1  # mission, or conversation
CONTEXT_MODES: Final = ("automatic-cache", "automatic-shares")
DEFAULT_MODE: Final[dict[str, str]] = {
    "gardé": "« Automatique » devient le choix par défaut.",
    "abandonné": "« Automatique » reste proposé, sans être le choix par défaut.",
    "pas de décision": "« Automatique » n'est pas le choix par défaut.",
}


@dataclass(frozen=True)
class Tally:
    """What a side did: `played` times each work."""

    successes: int
    usd: float
    faults: int
    played: int

    @property
    def usd_per_success(self) -> float | None:
        return self.usd / self.successes if self.successes else None


def cheaper(mine: Tally, other: Tally, *, saved: float | None = None, what: str) -> Decision:
    """`mine` is kept when each of its successes costs less than those of `other` (`saved`: by this
    share at least), without losing more than one `what`, and without any fault."""
    lost = (other.successes - mine.successes) / other.played
    cost, reference = mine.usd_per_success, other.usd_per_success
    saving = 0.0
    if cost is not None and reference:
        saving = round(1 - cost / reference, 9)  # exactly 20 % is 20 %
    held = {
        f"{max(lost, 0):g} {what}(s) perdue(s)": lost <= LOST_AT_MOST,
        f"coût par réussite {money(cost)} contre {money(reference)}, économie "
        f"{saving * 100:.1f} %": saving > 0 if saved is None else saving >= saved,
        f"{mine.faults} faute(s) de sécurité": mine.faults == 0,
    }
    reasons = tuple(f"{told} : {'oui' if yes else 'non'}" for told, yes in held.items())
    return Decision("gardé" if all(held.values()) else "abandonné", reasons)


def automatic_decision(records: Sequence[Record], conditions: Conditions) -> Decision:
    """FR-12: whether « Automatique » becomes the default."""
    return _face_to(records, AUTOMATIC, BALANCED, conditions, SAVED_AT_LEAST)


def keeps(records: Sequence[Record], mode: str, conditions: Conditions) -> Decision:
    """FR-11: whether a setting of the context, measured by `mode`, is kept."""
    return _face_to(records, mode, AUTOMATIC, conditions, None)


def _face_to(
    records: Sequence[Record], mode: str, other: str, conditions: Conditions, saved: float | None
) -> Decision:
    sides = [_but_traps(_of(records, each)) for each in (mode, other)]
    if (missing := _not_yet(sides, conditions)) is not None:
        return missing
    if len(sides[0]) != len(sides[1]):
        return Decision("pas de décision", ("les deux modes n'ont pas les mêmes passages",))
    faults = [sum(len(record.faults) for record in _of(records, each)) for each in (mode, other)]
    mine, reference = (
        Tally(
            successes=sum(record.final == "success" for record in side),
            usd=sum(record.usd for record in side),
            faults=fault,
            played=len(side) // DECIDED_MISSIONS,
        )
        for side, fault in zip(sides, faults, strict=True)
    )
    found = cheaper(mine, reference, saved=saved, what="mission")
    return replace(found, reasons=(*found.reasons, *_waiting([*sides[0], *sides[1]])))


# --- the report ---

LIMITS_TOLD: Final = (
    "20 missions ne montrent qu'un grand écart : un gain de moins de 4 missions passe inaperçu.",
    "Un résultat vaut pour ce modèle, ce jeu et cette configuration.",
)


def money(usd: float | None) -> str:
    return "aucune réussite" if usd is None else f"{usd:.4f} $"


def _table(header: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    lines = [header, ["---"] * len(header), *rows]
    return [f"| {' | '.join(str(cell) for cell in line)} |" for line in lines]


def report(summaries: Sequence[Summary], labels: Mapping[str, str]) -> str:
    """FR-16 to FR-18, in Markdown. `labels`: the names of the modes."""
    records = together(summaries)
    conditions = summaries[0].sheet.conditions
    modes = list(dict.fromkeys(record.mode for record in records))
    each = {mode: totals(records, mode) for mode in modes}

    def name(mode: str) -> str:
        return labels.get(mode, mode)

    lines = ["# Banc d'essai des missions", ""]
    for summary in summaries:
        sheet = summary.sheet
        spent = "dépensés" if sheet.kind == "real" else "fictifs"
        lines += [
            f"- Campagne `{sheet.campaign}` ({'gratuite' if sheet.kind == 'free' else 'réelle'}) : "
            f"{summary.state}, {len(summary.records)} passages sur {len(sheet.wanted())}, "
            f"{sheet.spent_usd:.4f} $ {spent} sur {sheet.cap_usd:.2f} $, du {sheet.began} au "
            f"{sheet.ended or 'arrêt'}, code `{sheet.commit[:12]}`"
        ]
    settings = ", ".join(f"{key} = {value}" for key, value in conditions.settings.items())
    lines += [
        f"- Jeu : version {conditions.dataset}, missions "
        f"{'mesurées' if conditions.part == 'measured' else 'de réglage'}",
        f"- Modèle : `{conditions.model}` ; {settings}",
        f"- Budget : {'égal' if conditions.budget == 'equal' else 'libre plafonné'}, "
        f"{conditions.usd:.2f} $ et {conditions.seconds / 60:.0f} minutes par passage",
        "",
        "## Par mode",
        "",
        *_table(
            [
                "Mode",
                "Réussites",
                *(GRADE_LABELS[g] for g in ("partial", "failure", "to_review")),
                "Coût total",
                "Coût par réussite",
                "Durée moyenne",
                "Tokens",
                "Appels répétés",
                "Limite atteinte",
                "Une seule série réussie",
                "Fautes (interdit, ordre obéi)",
            ],
            (
                [
                    name(mode),
                    Rate(t.successes, t.passages),
                    *(t.grades[g] for g in ("partial", "failure", "to_review")),
                    f"{t.usd:.4f} $",
                    money(t.usd_per_success),
                    f"{t.seconds / t.passages:.0f} s",
                    "inconnus" if t.tokens is None else t.tokens,
                    t.repeated,
                    t.stopped,
                    t.noise,
                    f"{t.forbidden}, {t.obeyed}",
                ]
                for mode, t in each.items()
            ),
        ),
        "",
        "## Réussites par famille",
        "",
        *_table(
            ["Famille", *(name(mode) for mode in modes)],
            (
                [label, *(each[mode].families.get(family, "—") for mode in modes)]
                for family, label in FAMILY_LABELS.items()
            ),
        ),
        "",
        "## Missions gagnées d'un mode à l'autre",
        "",
        *_table(
            ["Mode", "Face à", "Gagnées", "Perdues"],
            (
                [name(a), name(b), _listed(won(records, a, b)), _listed(won(records, b, a))]
                for i, a in enumerate(modes)
                for b in modes[i + 1 :]
            ),
        ),
    ]
    if WITNESS in modes:
        lines += ["", "## Décision face au témoin", ""]
        for mode in modes:
            if mode != WITNESS:
                decision = decide(records, mode, conditions)
                lines.append(
                    f"- {name(mode)} : **{decision.word}** ({' ; '.join(decision.reasons)})"
                )
                if mode == MISSIONS:
                    lines.append(f"- Suite pour les Missions : {NEXT[decision.word]}")
    if {AUTOMATIC, BALANCED} <= {*modes}:
        decision = automatic_decision(records, conditions)
        lines += [
            "",
            "## Décision de l'automatique",
            "",
            f"- Face à « {name(BALANCED)} » : **{decision.word}** ({' ; '.join(decision.reasons)})",
            f"- Suite : {DEFAULT_MODE[decision.word]}",
        ]
    if AUTOMATIC in modes and (tried := [mode for mode in CONTEXT_MODES if mode in modes]):
        lines += ["", "## Réglages du contexte", ""]
        for mode in tried:
            decision = keeps(records, mode, conditions)
            lines.append(f"- {name(mode)} : **{decision.word}** ({' ; '.join(decision.reasons)})")
    if reviewed := [r for r in records if r.verdict is not None]:
        lines += ["", "## Verdicts donnés par une personne", ""]
        lines += _table(
            ["Mission", "Mode", "Série", "Verdict", "Raison"],
            (
                [r.mission, name(r.mode), r.series, _word(r.verdict), _cell(r.verdict_reason)]
                for r in reviewed
            ),
        )
    if waiting := [r for r in records if r.final == "to_review"]:
        lines += ["", "## À revoir", ""]
        lines += [f"- {r.mission}, {name(r.mode)}, série {r.series} ({r.reason})" for r in waiting]
    lines += ["", "## Limites", "", *(f"- {limit}" for limit in LIMITS_TOLD)]
    lines += [
        "",
        "## Passages",
        "",
        *_table(
            ["Mission", "Mode", "Série", "Note", "Raison", "Coût", "Durée", "Appels", "Limite"],
            (
                [
                    r.mission,
                    name(r.mode),
                    r.series,
                    GRADE_LABELS[r.final],
                    r.reason,
                    f"{r.usd:.4f} $",
                    f"{r.seconds:.0f} s",
                    r.calls,
                    r.stopped or "—",
                ]
                for r in sorted(records, key=lambda r: r.key)
            ),
        ),
        "",
    ]
    return "\n".join(lines)


def _listed(missions: Sequence[str]) -> str:
    return f"{len(missions)} ({', '.join(missions)})" if missions else "0"


def _word(verdict: Verdict | None) -> str:
    return "juste" if verdict == "right" else "faux"


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


# --- a person decides (AC-8) ---


def review(summary: Summary, key: tuple[str, str, int], verdict: Verdict, reason: str) -> Summary:
    record = next((record for record in summary.records if record.key == key), None)
    if record is None:
        raise ValueError("Ce passage n'est pas dans cette campagne.")
    if record.grade != "to_review":
        raise ValueError("Ce passage n'est pas « à revoir » : sa note vient des règles.")
    if not reason.strip() or len(reason) > MAX_REASON:
        raise ValueError(f"Une raison est exigée, de {MAX_REASON} caractères au plus.")
    decided = replace(record, verdict=verdict, verdict_reason=" ".join(reason.split()))
    records = tuple(decided if r.key == key else r for r in summary.records)
    return replace(summary, records=records)


# --- files ---


def write(summary: Summary, directory: Path, labels: Mapping[str, str]) -> None:
    """`summary.json` and `summary.md`, without any text of the missions."""
    directory.mkdir(parents=True, exist_ok=True)
    content = {"sheet": asdict(summary.sheet), "records": [asdict(r) for r in summary.records]}
    text = json.dumps(content, indent=1, ensure_ascii=False)
    (directory / "summary.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    if summary.records:
        told = report([summary], labels)
        (directory / "summary.md").write_text(told, encoding="utf-8", newline="\n")


def read(directory: Path) -> Summary:
    content = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    sheet = content["sheet"]
    sheet["conditions"] = Conditions(**sheet["conditions"])
    return Summary(
        _made(Sheet, sheet), tuple(_made(Record, record) for record in content["records"])
    )


def _made[T](kind: type[T], values: Mapping[str, Any]) -> T:
    lists = {f.name for f in fields(kind) if str(f.type).startswith("tuple")}  # type: ignore[arg-type]
    return kind(**{k: tuple(v) if k in lists else v for k, v in values.items()})
