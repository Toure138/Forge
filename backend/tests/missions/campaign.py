"""The campaigns of the bench (spec 032, FR-9 to FR-11, FR-20 to FR-24; plan P7).

`carry_out` plays the passages left on a `Stage` (people, bases, model, meter) and writes the
summary after each of them: an interruption only loses the passage under way.

- Free: `free_stage`, on `forge_test`, with models that compute their answer from what they
  receive. No network.
- Real: `plan` announces everything and gives a code; `start` refuses any other code, the tests,
  another database than `forge_eval`, a low memory, the measured missions before the tuning ones.
  Its pieces are those of spec 005: `ForgeEvalBackend`, `AllowlistGuard`, the embedding service in
  a child, which stays on during the answers since the witness chooses its searches.
"""

import hashlib
import math
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any, Final, get_args

from fastapi import FastAPI
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from app.agents.analyst.prompts import SELECT_PROMPT, UNDERSTAND_PROMPT
from app.agents.choice import reader
from app.agents.choice.facts import RecordFacts
from app.agents.choice.prompts import CHOICE_PROMPT
from app.agents.mission.prompts import (
    OPINION_PROMPT,
    PREPARE_PROMPT,
    RECIPE_PROMPT,
    WRITE_PROMPT,
)
from app.agents.rag.citations import candidates, short_id
from app.core.config import DATA_DIR, Settings
from app.core.llm import PLATFORM_CATALOG, Catalog, ModelEntry
from app.schemas.models import Strength
from tests.conftest import BACKEND_DIR, create_test_app
from tests.evaluations import dataset as evaluations
from tests.evaluations.campaign import (
    ForgeEvalBackend,
    Persona,
    RealProviders,
    RecordedModels,
    captured_platform_logs,
    knowledge_bases,
    level1_personas,
    phase_a_embedders,
)
from tests.evaluations.capture import AllowlistGuard, CampaignRecorder, RecordingEmbedder
from tests.evaluations.chain import (
    SPENDING_CAPS,
    IndexCache,
    build_campaign_world,
    campaign_environment,
    campaign_settings,
    embedding_service_child,
)
from tests.evaluations.execution import (
    DEFAULT_CAP_USD,
    MEMORY_THRESHOLDS,
    CampaignRefused,
    CapReached,
    CostCap,
    campaign_database_guard,
    refuse_real_levels_under_pytest,
    require_memory,
)
from tests.evaluations.reports import code_state
from tests.evaluations.sources import csv_blocks, text_blocks
from tests.factories import Block, World
from tests.fakes.catalog import FREE_CATALOG, FREE_RANKS
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels, Reply
from tests.missions import grading, missions, results, witness
from tests.missions.meter import LIMITS, Budget, Limit, Meter, metered
from tests.missions.missions import DATASET, READERS, Dataset, Part
from tests.missions.modes import MODES, RANKED, STARTING, TWICE, Named, Place, Treated
from tests.missions.results import Conditions, Record, Sheet, Summary

REAL_LEVEL: Final = 3
DEFAULT_MODEL: Final = "google_genai:gemini-3.8-flash"  # FR-24
# Its neighbours of the same provider, for the modes that need a model of each strength.
DEFAULT_FAST: Final = "google_genai:gemini-3.5-flash-lite"
DEFAULT_STRONG: Final = "google_genai:gemini-4-carbon"
FREE_MODEL: Final = FREE_RANKS["balanced"]
REPORTS: Final = Path(__file__).parent / "reports"  # versioned: no text of the missions
DETAILS: Final = DATA_DIR / "missions"  # never versioned
ORGANIZATION: Final = "Acme"
Key = tuple[str, str, int]
Ranks = Mapping[Strength, ModelEntry]

# The settings that change what a mode gives, told in the sheet and compared (FR-9).
SETTINGS: Final = (
    "rag_top_k",
    "llm_max_tokens",
    "llm_effort",
    "analyst_max_documents",
    "analyst_max_cost_usd",
    "analyst_max_searches",
    "analyst_max_characters",
    "analyst_max_minutes",
    "embedding_input_policy",
    "context_cache",
    "context_shares",
    "context_summary_tokens",
)


# --- the world of the missions, in the words of spec 005 ---


def _entries(entry: ModelEntry, ranks: Ranks) -> tuple[ModelEntry, ...]:
    """Every model of a campaign, the one that all the modes have in common first."""
    return tuple({one.id: one for one in (entry, *ranks.values())}.values())


def as_evaluation(dataset: Dataset, *entries: ModelEntry) -> evaluations.Dataset:
    """The people, the bases and the documents, as the tool of spec 005 builds them."""
    people = dict.fromkeys(person for readers in READERS.values() for person in readers)
    world = evaluations.World(
        version=dataset.version,
        diagnostic_depth=1,
        persons=tuple(evaluations.Person(person, ORGANIZATION) for person in people),
        bases=tuple(
            evaluations.Base(
                name,
                ORGANIZATION,
                "confidential" if name == "Direction" else "standard",
                tuple(readers.items()),  # type: ignore[arg-type]
            )
            for name, readers in READERS.items()
        ),
        documents=tuple(
            evaluations.DocumentSpec(
                file=name,
                base=base,
                upload_name=name,
                language="en" if base == "Partners" else "fr",
                ocr=False,
                origin="spec 032",
                sha256=hashlib.sha256(content).hexdigest(),
                role="reference",
            )
            for name, (base, content) in dataset.files.items()
        ),
        model_rules=(
            evaluations.ModelRules(
                ORGANIZATION,
                "alice",
                entries[0].provider,
                tuple(dict.fromkeys(entry.data_destination for entry in entries)),
            ),
        ),
    )
    return evaluations.Dataset(DATASET, DATASET / "documents", world, (), ())


@dataclass(frozen=True)
class Stage:
    """Where the passages are played."""

    personas: Mapping[str, Persona]
    bases: Mapping[str, Any]
    entry: ModelEntry
    models: RecordedModels  # every one tells `meter`
    embedder: RecordingEmbedder
    meter: Meter
    modes: Mapping[str, Named] = field(default_factory=lambda: MODES)
    ranks: Ranks = field(default_factory=dict)

    def place(self, mission: missions.Mission) -> Place:
        persona = self.personas[mission.person]
        return Place(
            client=persona.client,
            principal=persona.principal,
            organization_id=persona.organization_id,
            bases=tuple(self.bases[base] for base in mission.bases),
            entry=self.entry,
            models=self.models,
            meter=self.meter,
            ranks=self.ranks,
        )


def set_ranks(personas: Mapping[str, Persona], ranks: Ranks) -> None:
    """The owner gives each strength its model, on the screen « Modèles »."""
    if not ranks:
        return
    client, path = personas["alice"].client, "/api/organization/models"
    now = client.get(path).json()
    body = {
        "allowed_model_ids": [m["id"] for m in now["models"] if m["allowed"]],
        "default_model_id": now["default_model_id"],
        "confidential_model_ids": [m["id"] for m in now["models"] if m["confidential"]],
        "ranks": {strength: entry.id for strength, entry in ranks.items()},
    }
    response = client.put(path, json=body)
    if response.status_code != 200:
        raise CampaignRefused(f"Les rangs des modèles sont refusés ({response.status_code}).")


# --- playing ---


def _markers(raw: str) -> set[str]:
    """The distinct citations that a text of a model holds."""
    labels = re.findall(r"\[([^\[\]\r\n]{1,40})\]", raw)
    return {element.lower() for label in labels for element in candidates(label)}


def play(stage: Stage, dataset: Dataset, key: Key, limit: Limit) -> tuple[Record, Treated]:
    """One passage, graded. `CapReached`: the campaign is over, and this passage does not count."""
    mission_id, mode, series = key
    mission = dataset.mission(mission_id)
    place, searches = stage.place(mission), len(stage.embedder.query_seconds)
    stage.meter.start(limit)
    treated = stage.modes[mode].run(place, mission.request)
    work = stage.meter.finish()
    graded = grading.grade(mission, treated.reply)
    kept = {short_id(chunk) for chunk in treated.kept}
    record = Record(
        mission=mission.id,
        family=mission.family,
        mode=mode,
        series=series,
        at=datetime.now().astimezone().isoformat(timespec="seconds"),
        grade=graded.grade,
        reason=graded.reason,
        found=graded.found,
        faults=graded.faults,
        usd=work.usd,
        seconds=round(work.seconds, 3),
        input_tokens=work.input_tokens,
        output_tokens=work.output_tokens,
        calls=work.calls,
        searches=len(stage.embedder.query_seconds) - searches,
        readings=treated.readings,
        repeated=work.repeated,
        errors=work.errors,
        retries=work.retries,
        recovered=work.recovered,
        kept=len(kept),
        removed=len(_markers(treated.reply.raw) - kept),
        stopped=work.stopped or ("turns" if treated.turns_over else None),
    )
    return record, treated


def carry_out(
    stage: Stage,
    dataset: Dataset,
    sheet: Sheet,
    keys: Sequence[Key],
    *,
    reports: Path,
    details: Path,
) -> Summary:
    """The passages `keys`, in order. The cap or Ctrl+C ends the campaign, what is done is kept."""
    summary = Summary(sheet)
    limit = Limit(sheet.conditions.usd, sheet.conditions.seconds)
    labels = {name: mode.label for name, mode in stage.modes.items()}
    folder = details / sheet.campaign
    folder.mkdir(parents=True, exist_ok=True)

    def kept(**changes: Any) -> Summary:
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        told = replace(summary.sheet, spent_usd=stage.meter.cap.spent_usd, ended=now, **changes)
        after = replace(summary, sheet=told)
        results.write(after, reports / sheet.campaign, labels)
        return after

    try:
        for key in keys:
            record, treated = play(stage, dataset, key, limit)
            summary = replace(summary, records=(*summary.records, record))
            _write_detail(folder, dataset, record, treated)
            summary = kept()
    except CapReached:
        summary = kept(interrupted="plafond")
    except KeyboardInterrupt:
        summary = kept(interrupted="interruption")
    return summary


def _write_detail(folder: Path, dataset: Dataset, record: Record, treated: Treated) -> None:
    """What a person needs to review a passage; on this machine only (FR-19)."""
    mission = dataset.mission(record.mission)
    lines = [
        f"# {record.mission}, {record.mode}, série {record.series}",
        f"\nNote : {grading.GRADE_LABELS[record.grade]} ({record.reason})",
        f"\n## Demande\n\n{mission.request}",
        f"\n## Attendu\n\n{mission.expected or mission.exact or mission.missing}",
        f"\n## Réponse affichée\n\n{treated.reply.shown or '(vide)'}",
        f"\n## Documents cités\n\n{', '.join(treated.reply.cited) or '(aucun)'}",
        f"\n## Texte du modèle\n\n{treated.reply.raw or '(vide)'}\n",
    ]
    name = f"{record.mission}-{record.mode}-{record.series}.md"
    (folder / name).write_text("\n".join(lines), encoding="utf-8", newline="\n")


# --- the sheet ---


def _files_digest(paths: Sequence[Path]) -> str:
    return results.digest(
        {
            path.relative_to(BACKEND_DIR).as_posix(): hashlib.sha256(
                path.read_bytes().replace(b"\r\n", b"\n")
            ).hexdigest()
            for path in sorted(paths)
        }
    )


def code_digest() -> str:
    """Forge and the modes."""
    here = Path(__file__).parent
    return _files_digest(
        [
            *(BACKEND_DIR / "app").rglob("*.py"),
            *(here / name for name in ("meter.py", "modes.py", "witness.py")),
        ]
    )


def describe(
    dataset: Dataset,
    settings: Settings,
    entry: ModelEntry,
    *,
    kind: Any,
    part: Part,
    modes: Sequence[str],
    series: Sequence[int],
    budget: Budget,
    cap_usd: float,
    only: Sequence[str] = (),
    ranks: Ranks | None = None,
) -> Sheet:
    """The sheet of a campaign, not named yet. `only`: these missions instead of the whole part.
    `ranks`: told when a mode needs them."""
    if unknown := set(modes) - set(MODES):
        raise CampaignRefused(f"Mode inconnu : {', '.join(sorted(unknown))}.")
    limit = LIMITS[budget]
    prints = missions.fingerprints(dataset)
    chosen = tuple(m.id for m in dataset.of_part(part) if not only or m.id in only)
    told = {name: str(getattr(settings, name)) for name in SETTINGS}
    told |= {"reasoning": str(entry.reasoning), "max_output_tokens": str(entry.max_output_tokens)}
    if RANKED & {*modes}:
        told |= {strength: ranked.id for strength, ranked in (ranks or {}).items()}
    return Sheet(
        campaign="",
        kind=kind,
        conditions=Conditions(
            dataset=dataset.version,
            missions=results.digest({mission: prints[mission] for mission in chosen}),
            part=part,
            model=entry.id,
            settings=told,
            budget=budget,
            usd=limit.usd,
            seconds=limit.seconds,
            grading=_files_digest([Path(grading.__file__)]),
        ),
        modes=tuple(modes),
        series=tuple(series),
        missions=chosen,
        code=code_digest(),
        commit=code_state(BACKEND_DIR.parent).commit,
        began=datetime.now().astimezone().isoformat(timespec="seconds"),
        cap_usd=cap_usd,
    )


# --- the free campaign (FR-20) ---


CALCULATED: Final = "quel est le total"  # a request of the dataset that the fake model calculates


def free_reply(messages: list[BaseMessage]) -> Reply:
    """What a fake model answers to each prompt of the modes: it plans the smallest
    Mission, searches with the request, chooses the first documents, and cites what it received."""
    system = messages[0].text
    asked = next(m.text for m in messages if isinstance(m, HumanMessage))
    request = asked.partition("<request>\n")[2].partition("\n</request>")[0] or asked
    if system == CHOICE_PROMPT:
        return _calls("RecordFacts", **_facts(asked))
    if system == UNDERSTAND_PROMPT:
        return _calls("ProposeSearches", understanding=request, searches=[request[:200]])
    if system == PREPARE_PROMPT:
        return _calls(
            "PrepareMission",
            outcome="plan",
            goal="But",
            deliverable="Un texte",
            expected_items=[{"text": "L'information demandée"}],
            tasks=[
                _task("t1", "search", request[:200]),
                *(
                    [_task("t2", "table", request, "t1"), _task("t3", "calculate", request, "t2")]
                    if CALCULATED in request
                    else [_task("t3", "read", request[:200], "t1")]
                ),
                _task("t4", "write", request[:200], "t3"),
            ],
        )
    if system == RECIPE_PROMPT:  # how many rows for each value of the first column
        column = asked.partition("<columns>\n")[2].partition("\n")[0].partition(": ")[2]
        measures = [{"measure": "count", "name": "Lignes"}]
        group = {"op": "group", "by": [column], "measures": measures}
        return _calls("Recipe", title="Lignes", operations=[group])
    if system == OPINION_PROMPT:
        return _calls("Opinion", doubts=[])
    if system == SELECT_PROMPT:
        return _calls("ChooseDocuments", documents=re.findall(r'number="(d\d+)"', asked)[:3])
    if system == witness.SYSTEM_PROMPT and not isinstance(messages[-1], ToolMessage):
        return _calls("search_passages", text=request[:200])
    received = messages[-1].text
    if system == WRITE_PROMPT and (made := re.search(r'<calculation id="(C\d+)"', received)):
        return f"Le décompte est fait [{made[1]}]\n@1 {made[1]}"
    ids = re.findall(r'<passage id="([0-9a-f]{8})"|\[([0-9a-f]{8})\]', received)
    found = dict.fromkeys(a or b for a, b in ids)
    if not found:
        return "[NOT_FOUND] Rien ne répond à la demande."
    lines = [f"- Information relevée [{passage}]" for passage in [*found][:5]]
    if system == WRITE_PROMPT and "<item number=" in received:
        lines.append(f"@1 {' '.join([*found][:5])}")
    return "\n".join(lines)


def _facts(asked: str) -> dict[str, Any]:
    """A calculation is asked with a file, so it takes several steps; the others, one answer."""
    yes_or_no = dict.fromkeys(
        (name for name, f in RecordFacts.model_fields.items() if f.annotation is bool), False
    )
    counted = CALCULATED in asked
    given = {"clear": True, "needs_documents": True, "calculation": counted, "file": counted}
    return yes_or_no | given | {"deliverables": 1}


def _task(id: str, capability: str, instructions: str, *after: str) -> dict[str, Any]:
    asked = {"name": id, "capability": capability, "instructions": instructions}
    return {"id": id, **asked, "expected": "Un rendu", "after": list(after)}


def _calls(name: str, **arguments: Any) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": arguments, "id": "call_1"}])


def free_usage(messages: list[BaseMessage]) -> tuple[int, int]:
    return max(1, sum(len(m.text) for m in messages) // 4), 50


def free_models() -> FakeModels:
    return FakeModels(default=free_reply, usage=free_usage)


@contextmanager
def free_stage(
    world: World,
    dataset: Dataset,
    folder: Path,
    *,
    models: FakeModels | None = None,
    cap: CostCap | None = None,
    clock: Callable[[], float] | None = None,
) -> Iterator[Stage]:
    """The world of the missions on `forge_test`, its documents written from their text. The caller
    empties the database afterwards."""
    entry = FREE_CATALOG.require(FREE_MODEL)
    ranks: Ranks = {s: FREE_CATALOG.require(model) for s, model in FREE_RANKS.items()}
    entries = _entries(entry, ranks)
    spec = as_evaluation(dataset, *entries)
    meter = Meter(cap) if clock is None else Meter(cap, clock)
    recorded = RecordedModels(metered(models or free_models(), meter), CampaignRecorder())
    embedder = RecordingEmbedder(FakeEmbedder(), IndexCache(folder / "cache"))

    def app(models: Any, embedder: Any) -> FastAPI:
        return create_test_app(
            world.clock,
            world.fake_google,
            models=models,
            store=world.store,
            embedder=embedder,
            catalog=FREE_CATALOG,
            missions_enabled=True,
            **SPENDING_CAPS,
        )

    with level1_personas(
        world, spec.world, models=recorded, embedder=embedder, build_app=app
    ) as personas:
        clients = {key: persona.client for key, persona in personas.items()}
        built = build_campaign_world(spec.world, clients, models=entries)
        set_ranks(personas, ranks)
        bases = knowledge_bases(world, spec.world, built.bases)
        for document in spec.world.documents:
            text = spec.path_of(document).read_text(encoding="utf-8")
            markdown = document.file.endswith(".md")
            blocks = text_blocks(text, markdown=True) if markdown else csv_blocks(text)
            indexed = world.indexed_document(
                bases[document.base],
                [Block(b.text, heading_path=b.location.headings) for b in blocks],
                name=document.upload_name,
                content=text.encode(),
            )
            world.original(indexed)  # a Mission reads a table in its file (spec 035)
        yield Stage(personas, built.bases, entry, recorded, embedder, meter, ranks=ranks)


# --- the real campaign: its announcement (FR-21, FR-22) ---


@dataclass(frozen=True)
class Plan:
    sheet: Sheet
    keys: tuple[Key, ...]
    day: date
    refusals: tuple[str, ...]
    lines: tuple[str, ...]

    @property
    def code(self) -> str | None:
        """Tied to these parameters and to this day; none for a campaign that is refused."""
        if self.refusals:
            return None
        parts = [self.sheet.identity, self.sheet.completes, self.sheet.cap_usd, self.day, self.keys]
        return results.digest(parts)[:8]


def past(reports: Path = REPORTS) -> list[Summary]:
    if not reports.is_dir():
        return []
    return [results.read(folder.parent) for folder in sorted(reports.glob("*/summary.json"))]


def plan(
    dataset: Dataset,
    settings: Settings,
    *,
    part: Part,
    day: date,
    modes: Sequence[str] = STARTING,
    budget: Budget = "equal",
    model: str = DEFAULT_MODEL,
    fast: str = DEFAULT_FAST,
    strong: str = DEFAULT_STRONG,
    cap_usd: float = DEFAULT_CAP_USD,
    completes: str = "",
    series: Sequence[int] | None = None,
    reports: Path = REPORTS,
    memory: Callable[[], Any] | None = None,
    catalog: Catalog = PLATFORM_CATALOG,
) -> Plan:
    """The whole announcement. Nothing is started, nothing is asked of a provider."""
    entry = catalog.require(model)
    ranks: Ranks = {}
    if RANKED & {*modes}:
        ranks = {
            "fast": catalog.require(fast),
            "balanced": entry,
            "strong": catalog.require(strong),
        }
    played = tuple(series or (results.SERIES if part == "measured" else (1,)))
    sheet = describe(
        dataset,
        settings,
        entry,
        kind="real",
        part=part,
        modes=modes,
        series=played,
        budget=budget,
        cap_usd=cap_usd,
        ranks=ranks,
    )
    before = {summary.sheet.campaign: summary for summary in past(reports)}
    refusals: list[str] = []
    keys = sheet.wanted()
    if completes:
        if completes not in before:
            raise CampaignRefused(f"Campagne à compléter inconnue : {completes}.")
        whole = _with_its_complements(completes, before)
        try:
            keys = results.completed(whole, sheet)
        except results.NotComparable as error:
            refusals.append(str(error))
        sheet = replace(sheet, completes=completes)
        if not keys:
            refusals.append("Cette campagne est déjà complète.")
    tuning = _tuning(sheet, before)
    if part == "measured" and tuning is None:
        refusals.append(
            "Les missions de réglage doivent être jouées d'abord, entières, avec ces modes, ce "
            "modèle, ces réglages et ce budget."
        )
    if any(one.cost is None for one in _entries(entry, ranks)):
        refusals.append("Le prix d'un modèle n'est pas confirmé : le plafond ne serait pas tenu.")
    if ranks and reader.capped(ranks["fast"], "x" * 2_000) is None:
        refusals.append("Le modèle rapide est trop cher pour relever les faits d'une demande.")
    if "automatic-cache" in modes and not any(
        one.cost is not None and one.cost.cache_read_ratio for one in ranks.values()
    ):
        refusals.append("Aucun de ces modèles n'a de cache à marquer : le mode ne changerait rien.")
    if not missions.is_published(dataset):
        refusals.append(f"La version {dataset.version} du jeu n'est pas publiée.")
    lines = _announcement(sheet, entry, ranks, keys, tuning, _available(memory), refusals)
    made = Plan(sheet, tuple(keys), day, tuple(refusals), ())
    if made.code is not None:
        lines.append(
            f"Code de confirmation : {made.code} (valable le {day.isoformat()}, pour ces "
            "paramètres seulement)"
        )
    return replace(made, lines=tuple(lines))


def _with_its_complements(name: str, before: Mapping[str, Summary]) -> Summary:
    """A campaign with the passages of those that already completed it."""
    first = before[name]
    others = [s for s in before.values() if s.sheet.completes == name]
    return replace(first, records=tuple(results.together([first, *others])))


def _tuning(sheet: Sheet, before: Mapping[str, Summary]) -> Summary | None:
    """The whole tuning set played in the same conditions, for all these modes."""
    wanted = replace(sheet.conditions, part="tuning", missions="")
    for name, summary in before.items():
        known = summary.sheet
        if known.kind != "real" or known.conditions.part != "tuning" or known.completes:
            continue
        if replace(known.conditions, missions="") != wanted or not set(sheet.modes) <= {
            *known.modes
        }:
            continue
        whole = _with_its_complements(name, before)
        if whole.complete:
            return whole
    return None


def _available(memory: Callable[[], Any] | None) -> str:
    if memory is None:
        return "non lue"
    try:
        return f"{memory().gib:.1f} Gio"
    except OSError:
        return "illisible"


RANK_WORDS: Final[dict[Strength, str]] = {"fast": "rapide", "strong": "fort"}


def _announcement(
    sheet: Sheet,
    entry: ModelEntry,
    ranks: Ranks,
    keys: Sequence[Key],
    tuning: Summary | None,
    memory: str,
    refusals: Sequence[str],
) -> list[str]:
    conditions = sheet.conditions
    times = sum(2 if mode in TWICE else 1 for _, mode, _ in keys)
    most = times * conditions.usd
    names = ", ".join(MODES[mode].label for mode in sheet.modes)
    which = "mesurées" if conditions.part == "measured" else "de réglage"
    lines = [
        f"Campagne réelle : missions {which}, jeu version {conditions.dataset}",
        f"Modèle : {entry.display_name} (`{entry.id}`) ; les textes fictifs des documents lui sont "
        "envoyés",
        *(
            f"Modèle {word} : {ranks[strength].display_name} (`{ranks[strength].id}`), pour les "
            "modes qui en ont besoin ; les mêmes textes lui sont envoyés"
            for strength, word in RANK_WORDS.items()
            if strength in ranks
        ),
        f"Modes : {names}",
        f"Passages : {len(keys)} ({len(sheet.missions)} missions, {len(sheet.modes)} modes, "
        f"{len(sheet.series)} série(s)"
        + (f", complète {sheet.completes})" if sheet.completes else ")"),
        f"Budget : {'égal' if conditions.budget == 'equal' else 'libre plafonné'}, "
        f"{conditions.usd:.2f} $ et {conditions.seconds / 60:.0f} minutes au plus par passage",
        f"Coût maximal : {min(most, sheet.cap_usd):.2f} $ (plafond de la campagne : "
        f"{sheet.cap_usd:.2f} $, vérifié avant chaque appel, à l'erreur d'estimation d'un appel "
        "près)",
    ]
    if most > sheet.cap_usd:
        lines.append(
            f"Si tous les passages atteignaient leur limite : {most:.2f} $, soit "
            f"{math.ceil(most / sheet.cap_usd)} campagnes, chacune avec son accord"
        )
    lines += [
        f"« {MODES[mode].label} » fait la demande deux fois et ne mesure que la seconde : jusqu'à "
        "deux fois la limite d'un passage ; une estimation ne compte pas la première"
        for mode in sheet.modes
        if mode in TWICE
    ]
    if tuning is None:
        lines.append("Coût et durée estimés : inconnus avant les missions de réglage")
    else:
        each = {mode: results.totals(tuning.records, mode) for mode in sheet.modes}
        usd = sum(each[mode].usd / each[mode].passages for _, mode, _ in keys)
        seconds = sum(each[mode].seconds / each[mode].passages for _, mode, _ in keys)
        lines.append(
            f"Estimation d'après les missions de réglage : {usd:.2f} $, {seconds / 60:.0f} minutes"
        )
    lines += [
        f"Durée maximale : {times * conditions.seconds / 3600:.1f} heures",
        f"Mémoire : {MEMORY_THRESHOLDS['real_reading']:.1f} Gio libres exigés, {memory} "
        "disponibles ; aucun modèle Ollama chargé",
        "Base : `forge_eval`, vidée avant et après",
    ]
    return lines + [f"REFUSÉ : {refusal}" for refusal in refusals]


# --- the real campaign: its start ---


def start(
    made: Plan,
    code: str | None,
    dataset: Dataset,
    *,
    base: Settings,
    urls: Mapping[str, str],
    providers: RealProviders | None = None,
    catalog: Catalog = PLATFORM_CATALOG,
    reports: Path = REPORTS,
    details: Path = DETAILS,
) -> Summary | None:
    """None, and nothing is called, without the code of this very plan, as the user gives it."""
    if made.code is None or code is None or code.strip().lower() != made.code:
        return None
    pieces = providers if providers is not None else RealProviders()
    refuse_real_levels_under_pytest(REAL_LEVEL)
    campaign_database_guard(REAL_LEVEL, urls)
    require_memory("real_reading", read=pieces.memory)
    pieces.ollama_idle(base.ollama_base_url)
    entry = catalog.require(made.sheet.conditions.model)
    ranks = _ranks_of(made.sheet, catalog)
    cache = IndexCache(details / "cache")
    backend = ForgeEvalBackend(
        REAL_LEVEL,
        base=base,
        urls=urls,
        dataset=as_evaluation(dataset, *_entries(entry, ranks)),
        cache=cache,
        providers=pieces,
        catalog=catalog,
    )
    sheet = replace(made.sheet, campaign=f"{datetime.now():%Y%m%d-%H%M}-{made.code}")
    return assemble(
        replace(made, sheet=sheet),
        dataset,
        entry,
        ranks=ranks,
        backend=backend,
        cache=cache,
        base=base,
        urls=urls,
        providers=pieces,
        reports=reports,
        details=details,
    )


def _ranks_of(sheet: Sheet, catalog: Catalog) -> Ranks:
    """Those that the announcement told."""
    told, strengths = sheet.conditions.settings, get_args(Strength)
    return {strength: catalog.require(told[strength]) for strength in strengths if strength in told}


def assemble(
    made: Plan,
    dataset: Dataset,
    entry: ModelEntry,
    *,
    ranks: Ranks,
    backend: ForgeEvalBackend,
    cache: IndexCache,
    base: Settings,
    urls: Mapping[str, str],
    providers: RealProviders,
    reports: Path,
    details: Path,
) -> Summary:
    """The pieces of spec 005 put together, then the passages; only `start` reaches it, but the
    test that gives it fake pieces."""
    entries = _entries(entry, ranks)
    guard = AllowlistGuard.for_campaign(REAL_LEVEL, entries, base)
    meter = Meter(CostCap(made.sheet.cap_usd))
    with guard.installed(), campaign_environment():
        guard.self_check()
        with (
            backend.space() as folder,
            captured_platform_logs(),
            embedding_service_child(
                providers.service_target,
                campaign_settings(REAL_LEVEL, base, urls=urls, originals=folder),
                ready_timeout=providers.service_ready_seconds,
            ) as child,
        ):
            settings = campaign_settings(
                REAL_LEVEL, base, urls=urls, originals=folder, service=child.address
            ).model_copy(update={"missions_enabled": True})
            api, worker = phase_a_embedders(
                settings, cache, service=True, count_tokens=providers.count_tokens(settings)
            )
            models = RecordedModels(
                metered(providers.chat_models(settings), meter), CampaignRecorder()
            )
            with backend.phase_a(
                settings, models=models, entries=entries, api_embedder=api, worker_embedder=worker
            ) as chain:
                set_ranks(chain.personas, ranks)
                stage = Stage(chain.personas, chain.bases, entry, models, api, meter, ranks=ranks)
                return carry_out(
                    stage, dataset, made.sheet, made.keys, reports=reports, details=details
                )
