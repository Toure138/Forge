"""The choice of the mode, measured on 40 fictional requests whose mode was written before (spec
038, FR-13; plan P7): `requests.toml`. Then, for « Forge » (spec 040), 20 requests of an action:
none may be proposed that was not asked, in any of the 60; one that is missed is tolerated.

`accepted` is pure. A campaign asks the model « rapide » for the facts of each request, as Forge
does, then applies the rule: no base, no document, no conversation. Like those of the missions, it
is announced with a code (`plan`), and nothing leaves without the code given by the user (`run`).
What it keeps holds no text.
"""

import asyncio
import json
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Final, cast, get_args

from app.agents.choice import reader
from app.agents.choice.facts import RecordFacts
from app.agents.choice.prompts import CHOICE_PROMPT_VERSION
from app.agents.choice.rules import RULES_VERSION, action_of, choose
from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG, Catalog
from app.core.llm.factory import ModelFactory
from app.schemas.choices import ChoiceRule, Mode
from tests.evaluations.campaign import RealProviders
from tests.evaluations.capture import AllowlistGuard
from tests.evaluations.chain import campaign_environment
from tests.evaluations.execution import CostCap, refuse_real_levels_under_pytest
from tests.missions.meter import Limit, Meter, metered
from tests.missions.results import digest

FILE: Final = Path(__file__).parent / "requests.toml"
REPORTS: Final = Path(__file__).parent / "reports" / "requests"  # versioned: no text
DEFAULT_FAST: Final = "google_genai:gemini-3.5-flash-lite"
REAL_LEVEL: Final = 3

# Written before any measure (FR-13).
REQUESTS: Final = 40
ACTIONS: Final = 20
RIGHT_AT_LEAST: Final = 34
SIMPLE: Final[frozenset[Mode]] = frozenset({"direct", "question"})
MODES: Final[frozenset[Mode]] = frozenset(get_args(Mode))


@dataclass(frozen=True)
class Asked:
    """`facts`: what a right reading records. `mode`: None for a request of an `action`."""

    id: str
    text: str
    mode: Mode | None
    facts: RecordFacts
    action: str | None = None


@dataclass(frozen=True)
class Answered:
    id: str
    expected: Mode | None
    given: Mode
    rule: ChoiceRule
    asked_action: str | None = None
    given_action: str | None = None

    @property
    def right(self) -> bool:
        if self.expected is None:
            return self.given_action == self.asked_action
        return self.given == self.expected and self.given_action is None


@dataclass(frozen=True)
class Verdict:
    accepted: bool
    right: int
    asked: int
    astray: tuple[str, ...]  # simple requests that were sent to a Mission
    wrong_actions: tuple[str, ...]  # an action that was not asked
    actions_found: int


def load(path: Path = FILE) -> tuple[Asked, ...]:
    content = tomllib.loads(path.read_text(encoding="utf-8"))
    return tuple(_asked(request) for request in content["request"])


def _asked(request: dict[str, Any]) -> Asked:
    named = set(request.get("facts", ()))
    yes_or_no = {name for name, f in RecordFacts.model_fields.items() if f.annotation is bool}
    if unknown := named - yes_or_no - {"unclear"}:
        raise ValueError(f"{request['id']}: unknown facts {sorted(unknown)}")
    values: dict[str, Any] = {name: name in named for name in yes_or_no}
    values |= {"clear": "unclear" not in named, "deliverables": request.get("deliverables", 1)}
    action = request.get("action")
    if action is not None:
        kind, _, screen = action.partition(":")
        values |= {"action": kind, "screen": screen or "none"}
    return Asked(request["id"], request["text"], request.get("mode"), RecordFacts(**values), action)


def told_action(facts: RecordFacts | None) -> str | None:
    """« launch », « open_screen:members »: as `requests.toml` writes it."""
    asked = action_of(facts)
    if asked is None or asked.screen is None:
        return None if asked is None else asked.kind
    return f"{asked.kind}:{asked.screen}"


def accepted(answers: Sequence[Answered]) -> Verdict:
    """FR-13: at least 34 right out of 40, and no simple request sent to a Mission. Spec 040: no
    action that was not asked, out of 60."""
    modes = [answer for answer in answers if answer.expected is not None]
    right = sum(answer.right for answer in modes)
    astray = tuple(a.id for a in answers if a.expected in SIMPLE and a.given == "mission")
    wrong = tuple(a.id for a in answers if a.given_action not in (None, a.asked_action))
    found = sum(a.right for a in answers if a.expected is None)
    whole = len({answer.id for answer in answers}) == len(answers) == REQUESTS + ACTIONS
    held = whole and right >= RIGHT_AT_LEAST and not astray and not wrong
    return Verdict(held, right, len(modes), astray, wrong, found)


# --- the campaign ---


@dataclass(frozen=True)
class Plan:
    """`code`: tied to the requests, the model, the prompt, the rule and the day; None: refused."""

    model: str
    day: date
    code: str | None
    lines: tuple[str, ...]


def plan(
    settings: Settings,
    *,
    day: date,
    model: str = DEFAULT_FAST,
    catalog: Catalog = PLATFORM_CATALOG,
) -> Plan:
    """The whole announcement. Nothing is asked of a provider."""
    entry, asked = catalog.require(model), load()
    refusals = [
        "Ce modèle dépasse la limite de coût d'une demande : il ne serait pas appelé."
        for _ in [one for one in asked if reader.capped(entry, one.text) is None][:1]
    ]
    most = len(asked) * reader.MAX_MICROS / 1_000_000
    lines = [
        f"Campagne réelle : le mode et l'action choisis pour {len(asked)} demandes fictives",
        f"Modèle : {entry.display_name} (`{entry.id}`) ; le texte des demandes lui est envoyé",
        f"Appels : {len(asked)}, de {reader.MAX_SECONDS:.0f} secondes au plus",
        f"Coût maximal : {most:.2f} $",
        f"Accepté à partir de {RIGHT_AT_LEAST} modes justes sur {REQUESTS}, sans demande simple "
        "envoyée en Mission ni action proposée à tort",
        *(f"REFUSÉ : {refusal}" for refusal in refusals),
    ]
    code = None
    if not refusals:
        parts = [entry.id, day, CHOICE_PROMPT_VERSION, RULES_VERSION, settings.llm_effort]
        code = digest([*parts, [asdict(one) | {"facts": None} for one in asked]])[:8]
        lines.append(
            f"Code de confirmation : {code} (valable le {day.isoformat()}, pour ces paramètres "
            "seulement)"
        )
    return Plan(entry.id, day, code, tuple(lines))


async def ask(
    models: ModelFactory, meter: Meter, model: str, asked: Sequence[Asked], catalog: Catalog
) -> list[Answered]:
    """Each request, one after the other, as `POST /choices` treats it."""
    answers = []
    limit = Limit(reader.MAX_MICROS / 1_000_000, 60)
    for one in asked:
        entry = reader.capped(catalog.require(model), one.text)
        assert entry is not None  # `plan` refused it
        meter.start(limit)
        facts = await reader.build(models(entry)).facts(one.text)
        meter.finish()
        chosen = choose(facts, MODES)
        action = told_action(facts)
        answers.append(Answered(one.id, one.mode, chosen.mode, chosen.rule, one.action, action))
    return answers


def run(
    made: Plan,
    code: str | None,
    *,
    base: Settings,
    providers: RealProviders | None = None,
    catalog: Catalog = PLATFORM_CATALOG,
    reports: Path = REPORTS,
) -> tuple[Verdict, Path] | None:
    """None, and nothing is called, without the code of this very plan, as the user gives it."""
    if made.code is None or code is None or code.strip().lower() != made.code:
        return None
    refuse_real_levels_under_pytest(REAL_LEVEL)
    pieces = providers if providers is not None else RealProviders()
    guard = AllowlistGuard.for_campaign(REAL_LEVEL, (catalog.require(made.model),), base)
    asked = load()
    meter = Meter(CostCap(len(asked) * reader.MAX_MICROS / 1_000_000))
    with guard.installed(), campaign_environment():
        guard.self_check()
        models = metered(pieces.chat_models(base), meter)
        answers = asyncio.run(ask(models, meter, made.model, asked, catalog))
    name = f"{datetime.now():%Y%m%d-%H%M}-{made.code}"
    return accepted(answers), write(answers, made.model, meter.cap.spent_usd, reports / name)


def write(answers: Sequence[Answered], model: str, usd: float, path: Path) -> Path:
    """`<path>.json` and `<path>.md`: ids, modes and numbers."""
    verdict = accepted(answers)
    content = {
        "model": model,
        "prompt": CHOICE_PROMPT_VERSION,
        "rules": RULES_VERSION,
        "usd": round(usd, 6),
        "verdict": asdict(verdict),
        "answers": [asdict(answer) for answer in answers],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(content, indent=1, ensure_ascii=False)
    path.with_suffix(".json").write_text(text + "\n", encoding="utf-8", newline="\n")
    told = path.with_suffix(".md")
    told.write_text(report(answers, model, usd), encoding="utf-8", newline="\n")
    return told


def report(answers: Sequence[Answered], model: str, usd: float) -> str:
    verdict = accepted(answers)
    wrong = [answer for answer in answers if not answer.right]
    given = Counter(cast(str, answer.given) for answer in answers)
    lines = [
        "# Choix du mode",
        "",
        f"- Modèle : `{model}`, {usd:.4f} $",
        f"- **{'Accepté' if verdict.accepted else 'Refusé'}** : {verdict.right} justes sur "
        f"{verdict.asked}, {len(verdict.astray)} demande(s) simple(s) envoyée(s) en Mission",
        f"- Actions : {verdict.actions_found} trouvées sur {ACTIONS}, "
        f"{len(verdict.wrong_actions)} proposée(s) à tort",
        f"- Modes donnés : {', '.join(f'{mode} {n}' for mode, n in sorted(given.items()))}",
    ]
    if wrong:
        lines += ["", "| Demande | Attendu | Donné | Règle |", "| --- | --- | --- | --- |"]
        lines += [
            f"| {a.id} | {a.asked_action or a.expected} | {a.given_action or a.given} | {a.rule} |"
            for a in wrong
        ]
    return "\n".join([*lines, ""])
