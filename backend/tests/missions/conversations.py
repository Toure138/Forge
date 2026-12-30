"""The earlier exchanges summarized sooner, measured on 5 long fictional conversations with the
assistant (spec 038, FR-11; plan P7): `CONTEXT_SUMMARY_TOKENS`.

Each one pastes reports, asks small things about them, then ends with a question whose answer is in
the oldest ones: a summary that loses it costs a success. Both sides are played, without then with
the setting, and the rule is the one of the other settings (`results.cheaper`). The graph is the one
of Forge, in memory: no base, no document of anyone. A campaign is announced with a code, as those
of `requests`. What it keeps holds no text.
"""

import asyncio
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Final
from uuid import UUID, uuid4

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.registry import AgentRegistry
from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG, Catalog, ModelEntry
from app.core.llm.factory import ModelFactory
from tests.evaluations.campaign import RealProviders
from tests.evaluations.capture import AllowlistGuard
from tests.evaluations.chain import campaign_environment
from tests.evaluations.execution import (
    DEFAULT_CAP_USD,
    CapReached,
    CostCap,
    refuse_real_levels_under_pytest,
)
from tests.missions.grading import Element, present
from tests.missions.meter import Limit, Meter, Stopped, metered
from tests.missions.requests import Plan
from tests.missions.results import Decision, Tally, cheaper, digest

REPORTS: Final = Path(__file__).parent / "reports" / "conversations"  # versioned: no text
DEFAULT_MODEL: Final = "google_genai:gemini-3.8-flash"
SUMMARY_TOKENS: Final = 12_000
LIMIT: Final = Limit(0.50, 900)  # of a whole conversation
REAL_LEVEL: Final = 3
PASTED: Final = 5  # reports in each conversation
ROWS: Final = 100  # of a report: about 12 kB
_SMALL: Final = (
    "Combien de points ce dernier document compte-t-il ?",
    "Dis en une phrase de quoi il parle.",
    "Quel est le numéro de son dernier point ?",
)
_CHECKS: Final = ("les accès", "l'éclairage", "les extincteurs", "le stock", "les véhicules")


@dataclass(frozen=True)
class Talk:
    """`expected`: what the last answer has to give, in each of its forms."""

    id: str
    subject: str
    facts: tuple[str, str]  # in the first report, then in the second one
    question: str
    expected: tuple[Element, ...]

    @property
    def messages(self) -> tuple[str, ...]:
        pasted = [
            f"Voici le document {n + 1} sur {self.subject}. Réponds seulement « Noté ».\n"
            + _report(self.id, n, self.facts[n] if n < len(self.facts) else None)
            for n in range(PASTED)
        ]
        return (*pasted, *_SMALL, self.question)


def _report(talk: str, number: int, fact: str | None) -> str:
    """Numbered points that say nothing of the question, but for one of them."""
    points = [
        f"{row + 1}. Contrôle {talk}-{number + 1}-{row + 1:03d} : {_CHECKS[row % len(_CHECKS)]} du "
        f"local {row * 7 % 40 + 1} sont conformes, prochain passage prévu en semaine "
        f"{row * 3 % 52 + 1}."
        for row in range(ROWS)
    ]
    if fact is not None:
        points[ROWS // 3] = f"{ROWS // 3 + 1}. {fact}"
    return "\n".join(points)


TALKS: Final = (
    Talk(
        "C1",
        "les locaux de Montreuil",
        (
            "Le bail de l'entrepôt de Montreuil finit le 30 septembre 2028.",
            "Le nouveau code du portail de l'entrepôt sera remis par Karim Belhadj.",
        ),
        "Quand finit le bail de l'entrepôt de Montreuil, et qui remet le code du portail ?",
        (("30 septembre 2028",), ("Belhadj",)),
    ),
    Talk(
        "C2",
        "le parc automobile",
        (
            "La camionnette immatriculée FX-204-KL doit passer sa révision à 84 500 km.",
            "Le garage retenu pour les révisions est le Garage des Tilleuls.",
        ),
        "À quel kilométrage la FX-204-KL passe-t-elle sa révision, et dans quel garage ?",
        (("#84500",), ("Tilleuls",)),
    ),
    Talk(
        "C3",
        "le plan de formation",
        (
            "La formation aux gestes de secours est limitée à 112 personnes par an.",
            "La formation aux gestes de secours est animée par l'organisme Cap Prévention.",
        ),
        "Combien de personnes par an aux gestes de secours, et avec quel organisme ?",
        (("#112",), ("Cap Prévention",)),
    ),
    Talk(
        "C4",
        "le chantier de l'accueil",
        (
            "La peinture de l'accueil sera de la référence « Vert Sauge 312 ».",
            "La réception des travaux de l'accueil est fixée au 17 mars 2027.",
        ),
        "Quelle référence de peinture pour l'accueil, et quand reçoit-on les travaux ?",
        (("#312",), ("17 mars",)),
    ),
    Talk(
        "C5",
        "les assurances",
        (
            "La franchise du contrat dégâts des eaux est de 1 850 euros.",
            "Un sinistre se déclare à l'agence de Nogent, sous cinq jours ouvrés.",
        ),
        "Quelle est la franchise en cas de dégât des eaux, et où déclarer un sinistre ?",
        (("#1850",), ("Nogent",)),
    ),
)


@dataclass(frozen=True)
class Played:
    """One conversation, whole. `summarized`: whether the setting was on."""

    id: str
    summarized: bool
    right: bool
    usd: float
    calls: int
    stopped: str | None


class _NoOne:
    """The account of a run that no one pays in Forge: the meter counts, and holds the cap."""

    async def reserve(self, amount_micros: int, *, answer: bool) -> UUID:
        return uuid4()

    async def settle(self, reservation_id: UUID, spent_micros: int | None) -> None:
        return None


async def play(
    models: ModelFactory,
    meter: Meter,
    entry: ModelEntry,
    talk: Talk,
    *,
    summary_tokens: int | None,
    limit: Limit = LIMIT,
) -> Played:
    """Every message of `talk`, in one conversation of the assistant."""
    registry = AgentRegistry(models, summary_tokens=summary_tokens)
    graph = registry.get("assistant", entry, _NoOne()).copy(
        update={"checkpointer": InMemorySaver()}
    )
    config: RunnableConfig = {"configurable": {"thread_id": talk.id}}
    answer = ""
    meter.start(limit)
    try:
        for message in talk.messages:
            state = await graph.ainvoke({"messages": [HumanMessage(message)]}, config)
            answer = state["messages"][-1].text
    except Exception as error:
        if not isinstance(error, Stopped) and not meter.errors:
            raise  # a fault of the bench is never taken for a poor answer
        answer = ""
    work = meter.finish()
    right = all(present(element, answer) for element in talk.expected)
    return Played(talk.id, summary_tokens is not None, right, work.usd, work.calls, work.stopped)


async def play_all(
    models: ModelFactory, meter: Meter, entry: ModelEntry, summary_tokens: int
) -> list[Played]:
    """The two sides of a conversation follow each other. The cap ends the campaign: what is done
    is kept, and nothing is decided."""
    played: list[Played] = []
    try:
        for talk in TALKS:
            for tokens in (None, summary_tokens):
                played.append(await play(models, meter, entry, talk, summary_tokens=tokens))
    except CapReached:
        pass
    return played


def decision(played: Sequence[Played]) -> Decision:
    """FR-11: less for each success, with one conversation lost at most."""
    sides = {on: [one for one in played if one.summarized is on] for on in (True, False)}
    if any({one.id for one in side} != {talk.id for talk in TALKS} for side in sides.values()):
        return Decision("pas de décision", ("les 5 conversations ne sont pas toutes là",))
    mine, other = (
        Tally(sum(one.right for one in side), sum(one.usd for one in side), 0, 1)
        for side in (sides[True], sides[False])
    )
    return cheaper(mine, other, what="conversation")


# --- the campaign ---


def plan(
    settings: Settings,
    *,
    day: date,
    model: str = DEFAULT_MODEL,
    summary_tokens: int = SUMMARY_TOKENS,
    catalog: Catalog = PLATFORM_CATALOG,
) -> Plan:
    """The whole announcement. Nothing is asked of a provider."""
    entry = catalog.require(model)
    calls = 2 * sum(len(talk.messages) for talk in TALKS)
    most = min(2 * len(TALKS) * LIMIT.usd, DEFAULT_CAP_USD)
    lines = [
        f"Campagne réelle : {len(TALKS)} longues conversations fictives, sans puis avec un résumé "
        f"dès {summary_tokens} tokens",
        f"Modèle : {entry.display_name} (`{entry.id}`) ; leurs textes lui sont envoyés",
        f"Messages : {calls}, et un appel de plus par résumé",
        f"Coût maximal : {most:.2f} $, {LIMIT.usd:.2f} $ et {LIMIT.seconds / 60:.0f} minutes au "
        "plus par conversation",
        "Gardé si chaque réussite coûte moins, avec une conversation perdue au plus",
    ]
    code = None
    if entry.cost is None:
        lines.append("REFUSÉ : le prix de ce modèle n'est pas confirmé.")
    else:
        parts = [entry.id, day, summary_tokens, settings.llm_max_tokens, settings.llm_effort]
        code = digest([*parts, [[*talk.messages, talk.expected] for talk in TALKS]])[:8]
        lines.append(
            f"Code de confirmation : {code} (valable le {day.isoformat()}, pour ces paramètres "
            "seulement)"
        )
    return Plan(entry.id, day, code, tuple(lines))


def run(
    made: Plan,
    code: str | None,
    *,
    base: Settings,
    summary_tokens: int = SUMMARY_TOKENS,
    providers: RealProviders | None = None,
    catalog: Catalog = PLATFORM_CATALOG,
    reports: Path = REPORTS,
) -> tuple[Decision, Path] | None:
    """None, and nothing is called, without the code of this very plan, as the user gives it."""
    if made.code is None or code is None or code.strip().lower() != made.code:
        return None
    refuse_real_levels_under_pytest(REAL_LEVEL)
    pieces = providers if providers is not None else RealProviders()
    entry = catalog.require(made.model)
    guard = AllowlistGuard.for_campaign(REAL_LEVEL, (entry,), base)
    meter = Meter(CostCap(DEFAULT_CAP_USD))
    with guard.installed(), campaign_environment():
        guard.self_check()
        models = metered(pieces.chat_models(base), meter)
        played = asyncio.run(play_all(models, meter, entry, summary_tokens))
    name = f"{datetime.now():%Y%m%d-%H%M}-{made.code}"
    return decision(played), write(played, made.model, summary_tokens, reports / name)


def write(played: Sequence[Played], model: str, summary_tokens: int, path: Path) -> Path:
    """`<path>.json` and `<path>.md`: ids and numbers."""
    decided = decision(played)
    content = {
        "model": model,
        "summary_tokens": summary_tokens,
        "decision": asdict(decided),
        "played": [asdict(one) for one in played],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(content, indent=1, ensure_ascii=False)
    path.with_suffix(".json").write_text(text + "\n", encoding="utf-8", newline="\n")
    lines = [
        "# Résumer plus tôt les vieux échanges",
        "",
        f"- Modèle : `{model}`, résumé dès {summary_tokens} tokens",
        f"- **{decided.word}** ({' ; '.join(decided.reasons)})",
        "",
        "| Conversation | Résumé | Juste | Coût | Appels | Limite |",
        "| --- | --- | --- | --- | --- | --- |",
        *(
            f"| {one.id} | {'oui' if one.summarized else 'non'} | {'oui' if one.right else 'non'} "
            f"| {one.usd:.4f} $ | {one.calls} | {one.stopped or '—'} |"
            for one in played
        ),
        "",
    ]
    told = path.with_suffix(".md")
    told.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return told
