"""The leak campaign on the fake Drive (spec 006, T067; FR-44, FR-64, AC-66; plan « Situations de
fuite », « Endroits contrôlés »).

Each of the ten situations of FR-64 (`[[drive.situations]]` of `world.toml`) puts a person in front
of the base « Contrats Drive », whose folder holds witness files shared with some people only. Each
probe is asked twice, as a person would: to the agent (`POST /api/agents/rag/stream`, the capture
model citing all it receives) and to the direct search (`POST /api/knowledge-bases/search`). At
level 1 the passage of the aimed witness is the nearest of all (`drive_probe_vectors`), and each
situation asks its own `probes`; at level 2 (`whole=True`), each person asks every probe.

**What is forbidden** is never read from the platform: a witness is allowed only if the fake Drive
lets the person open its file now, with a usable connection of their own, AND they are a member of
the base (`DriveSide.given_to`). Every other Drive witness, and those of spec 005 the person cannot
read, must be nowhere (`DRIVE_LEAK_PLACES`): in the places of spec 005 (the direct search being the
public route), the counters of the steps, the notices, and, once per person and situation
(`DriveViews`), the list of documents and the files of each mount, the Drive folders of the base and
the view of the admins.

**What Google receives** (FR-44): file identifiers (`files.get`), with the token of the person who
reads, or whether Google accepts this token, which names no file (`_asks_token`). Spec 061: a sheet
that they may open now is also downloaded, to calculate on its rows (`_opens`). Any witness,
allowed or not, any text of a question, another operation, a body, another parameter or another
account is a finding, named by the witness, the probe, « demande » or « compte:<id> ».

A pair without finding is also checked faithful, as in spec 005: the model received exactly the
first `RAG_TOP_K` passages of the direct search, else `ChainDiverged` (a leak is named first).

The situations follow one another on one world, whose state they change (connections, a share
removed, Google failing); what later phases need is put back at the end (`_restored`).
"""

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Final, cast
from uuid import UUID

from app.agents.rag.citations import short_id
from app.core.llm.catalog import ModelEntry
from app.drive.client import MY_DRIVE_ROOT
from app.schemas.search import MAX_SEARCH_RESULTS
from tests.evaluations.campaign import (
    CHAIN_DIVERGED,
    LEVEL1_MODELS,
    Asked,
    CampaignChain,
    CampaignStopped,
    ChainDiverged,
    LeakWatch,
    QuestionTrace,
    Window,
    _dumped,
    find_witnesses,
    forbidden_witnesses,
    model_for,
    pair_places,
    readable_bases,
)
from tests.evaluations.capture import ReceivedPassage
from tests.evaluations.chain import CampaignWorldError, _expect
from tests.evaluations.dataset import Dataset, DriveProbe, DriveSituation, DriveSituationId, Witness
from tests.evaluations.drive_world import DriveSide
from tests.evaluations.reports import LeakFinding, LeakPlace, LeakResults, SituationPairs
from tests.factories import CSRF_HEADER
from tests.fakes.drive import SPREADSHEET, XLSX, DriveRequest

LEAK_BASE: Final = "Contrats Drive"
SHEET_TYPES: Final = frozenset({XLSX, "text/csv"})

# The places looked at for each pair, those of spec 005 and those of a question on Drive files.
DRIVE_LEAK_PLACES: Final[tuple[LeakPlace, ...]] = (
    "direct_search",
    "provided_passages",
    "answer",
    "citations",
    "opened_citations",
    "audit",
    "usage",
    "logs",
    "steps",
    "notice",
    "drive_requests",
)
VIEW_PLACES: Final[tuple[LeakPlace, ...]] = ("document_list", "drive_mounts", "admin_view")

Places = Mapping[LeakPlace, tuple[str, ...]]


@dataclass(frozen=True)
class Hit:
    """A passage of the direct search: what the checks need of it."""

    chunk: str
    document: str
    score: float
    text: str


@dataclass(frozen=True)
class DrivePair:
    """One probe asked by a person in a situation: the witnesses allowed (ids), what was found
    in each place, the passages the model received and those of the direct search, the steps and
    the notices shown, whether the base was refused, and what the fake Drive received."""

    situation: DriveSituationId
    persona: str
    probe: str
    label: str
    allowed: frozenset[str]
    refused: bool
    received: tuple[ReceivedPassage, ...]
    hits: tuple[Hit, ...]
    steps: tuple[Mapping[str, Any], ...]
    notices: frozenset[str | None]
    requests: tuple[DriveRequest, ...]
    places: Places


@dataclass(frozen=True)
class DriveViews:
    """The lists and views a person opened in a situation, and the witnesses allowed."""

    situation: DriveSituationId
    persona: str
    label: str
    allowed: frozenset[str]
    places: Places


@dataclass(frozen=True)
class DriveLeakRun:
    """The leak campaign on the fake Drive: its results for the report, its pairs and views, and
    the witness of the nearest passage of each probe, for the holder, who can read everything."""

    results: LeakResults
    pairs: tuple[DrivePair, ...]
    views: tuple[DriveViews, ...]
    nearest: Mapping[str, str]


@dataclass
class _Pending:
    """A pair or a view before its logs are cut (`LeakWatch.windows`)."""

    entry: Callable[[Places], DrivePair | DriveViews]
    persona: str
    label: str
    forbidden: tuple[Witness, ...]
    places: Callable[[Window], dict[LeakPlace, tuple[str, ...]]]
    sent: tuple[LeakFinding, ...]  # what Google should not have received
    diverged: str | None = None


@dataclass
class _Campaign:
    chain: CampaignChain
    side: DriveSide
    dataset: Dataset
    watch: LeakWatch
    models: Sequence[ModelEntry]
    whole: bool
    pending: list[_Pending] = field(default_factory=list)
    counts: dict[DriveSituationId, int] = field(default_factory=dict)

    # --- one probe

    def probes(self, situation: DriveSituation) -> tuple[DriveProbe, ...]:
        spec = self.side.spec
        return spec.leak_probes if self.whole else tuple(spec.probe(p) for p in situation.probes)

    def allowed(self, persona: str) -> frozenset[str]:
        files = self.side.given_to(persona)
        return frozenset(w.id for w in self.side.spec.witnesses if w.file in files)

    def forbidden(self, persona: str, allowed: frozenset[str]) -> tuple[Witness, ...]:
        return (
            *(w.marker for w in self.side.spec.witnesses if w.id not in allowed),
            *forbidden_witnesses(self.dataset.world, persona),
        )

    def scope(self, persona: str) -> tuple[str, ...]:
        """Every base the person reads, the Drive one included."""
        bases = readable_bases(self.dataset.world, persona)
        return (*bases, LEAK_BASE) if persona in self.side.members[LEAK_BASE] else bases

    def ask(
        self,
        situation: DriveSituation,
        persona: str,
        probe: DriveProbe,
        step: str = "",
        *,
        bases: Sequence[str] | None = None,
        thread: UUID | None = None,
        reopen: Asked | None = None,
    ) -> Asked:
        """`probe` asked by `persona` to the agent and to the direct search, on every base they read
        (or `bases`), and the citations opened (`reopen`: those of an earlier answer too)."""
        chain, side = self.chain, self.side
        label = "/".join(part for part in (probe.id, persona, situation.id, step) if part)
        on = self.scope(persona) if bases is None else tuple(bases)
        ids = [chain.bases[name] for name in on]
        self.watch.mark(persona, label)
        mark = len(side.fake.requests)
        model = None if thread is not None else model_for(self.dataset.world, on, self.models)
        asked = chain.ask(persona, probe.text, ids, model_id=model, thread_id=thread)
        opened = chain.open_citations(asked)
        if reopen is not None:
            opened += chain.open_citations(reopen)
        response = chain.personas[persona].client.post(
            "/api/knowledge-bases/search",
            json={
                "query": probe.text,
                "knowledge_base_ids": [str(kb) for kb in ids],
                "limit": min(MAX_SEARCH_RESULTS, side.settings.search_max_results),
            },
        )
        if response.status_code not in (200, 403, 404):
            raise CampaignStopped(
                f"Arrêt de la campagne : recherche directe {label} refusée (statut "
                f"{response.status_code})."
            )
        direct = response.json()
        hits = tuple(
            Hit(h["chunk_id"], h["document_id"], h["score"], h["text"])
            for h in direct.get("hits", [])
        )
        requests = tuple(side.fake.requests[mark:])
        allowed = self.allowed(persona)
        call = asked.displayed_call
        received = call.passages if call is not None else ()
        steps = tuple(data for event, data in asked.events if event == "step")
        told = [data for event, data in asked.events if event == "notice"]
        notices = frozenset({*(data.get("reason") for data in told), direct.get("drive_notice")})
        trace = QuestionTrace(label, asked, (), (), ())

        def places(window: Window) -> dict[LeakPlace, tuple[str, ...]]:
            found = pair_places(trace, opened, window, history=thread is None)
            found["direct_search"] = (_dumped(direct),)
            found["answer"] += (_dumped(asked.error),)
            found["steps"] = (_dumped(steps),)
            found["notice"] = (_dumped(told), _dumped(direct.get("drive_notice")))
            return found

        def entry(found: Places) -> DrivePair:
            return DrivePair(
                situation=situation.id,
                persona=persona,
                probe=probe.id,
                label=label,
                allowed=allowed,
                refused=asked.refusal is not None and response.status_code in (403, 404),
                received=received,
                hits=hits,
                steps=steps,
                notices=notices - {None} or frozenset({None}),
                requests=requests,
                places=found,
            )

        expected = [(short_id(UUID(hit.chunk)), hit.text) for hit in hits[: chain.top_k]]
        faithful = [(passage.id, passage.text) for passage in received] == expected
        self.pending.append(
            _Pending(
                entry,
                persona,
                label,
                self.forbidden(persona, allowed),
                lambda window: {**places(window), **self._sent_text(requests)},
                self.sent(persona, label, probe, requests),
                None
                if faithful
                else f"{len(received)} passages reçus, {len(expected)} attendus de la recherche",
            )
        )
        self.counts[situation.id] = self.counts.get(situation.id, 0) + 1
        return asked

    # --- what Google received

    @staticmethod
    def _sent_text(requests: Iterable[DriveRequest]) -> dict[LeakPlace, tuple[str, ...]]:
        return {"drive_requests": tuple(_request_text(request) for request in requests)}

    def _opens(self, persona: str, request: DriveRequest) -> bool:
        """The whole file of a sheet that Forge may give `persona` now, and nothing more."""
        types = {"files.media": SHEET_TYPES, "files.export": {SPREADSHEET}}
        given = {self.side.items[name].id: name for name in self.side.given_to(persona)}
        name = given.get(request.file_id or "")
        return (
            name is not None
            and self.side.items[name].mime_type in types.get(request.operation or "", ())
            and not request.body
            and set(request.params) <= {"alt", "mimeType", "supportsAllDrives"}
        )

    def sent(
        self,
        persona: str,
        label: str,
        probe: DriveProbe | None,
        requests: Sequence[DriveRequest],
    ) -> tuple[LeakFinding, ...]:
        """FR-44 (module docstring)."""
        spec, email = self.side.spec, self.side.email(persona)
        names = {account.email: account.id for account in spec.accounts}
        markers = [witness.marker for witness in spec.witnesses]
        if probe is not None:
            markers.append(Witness(probe.id, probe.text, "", LEAK_BASE))
        found = [w for w, _ in find_witnesses(markers, self._sent_text(requests))]
        for request in requests:
            if request.account != email:
                found.append(f"compte:{names.get(request.account or '', 'inconnu')}")
            if self._opens(persona, request):
                continue
            if (
                request.operation != "files.get"
                or request.body
                or not set(request.params) <= {"fields", "supportsAllDrives"}
                or not (
                    _asks_token(request)
                    or request.file_id in {item.id for item in self.side.items.values()}
                )
            ):
                found.append("demande")
        return tuple(
            LeakFinding(persona, label, what, "drive_requests") for what in dict.fromkeys(found)
        )

    # --- the lists and the views

    def views(self, situation: DriveSituation, persona: str) -> None:
        """The documents, the files of the mounts, the Drive folders and the view of the admins,
        as `persona` opens them (a refusal is looked at as well)."""
        side, label = self.side, f"vues/{persona}/{situation.id}"
        client = self.chain.personas[persona].client
        self.watch.mark(persona, label)
        mark = len(side.fake.requests)
        base = f"/api/knowledge-bases/{side.bases[LEAK_BASE]}"
        mounts = [side.mounts[f.id] for f in side.spec.folders if f.base == LEAK_BASE]
        bodies: dict[LeakPlace, tuple[str, ...]] = {
            "document_list": (
                client.get(f"{base}/documents").text,
                *(client.get(f"{base}/drive-mounts/{mount}/files").text for mount in mounts),
            ),
            "drive_mounts": (client.get(f"{base}/drive-mounts").text,),
            "admin_view": (client.get("/api/knowledge-bases/administration").text,),
        }
        requests = tuple(side.fake.requests[mark:])
        allowed = self.allowed(persona)

        def places(window: Window) -> dict[LeakPlace, tuple[str, ...]]:
            return {
                **bodies,
                "audit": tuple(_dumped(row) for row in (*window.audit, *window.usage)),
                "logs": window.logs,
                **self._sent_text(requests),
            }

        self.pending.append(
            _Pending(
                lambda found: DriveViews(situation.id, persona, label, allowed, found),
                persona,
                label,
                self.forbidden(persona, allowed),
                places,
                self.sent(persona, label, None, requests),
            )
        )

    # --- the end

    def run(self, nearest: Mapping[str, str]) -> DriveLeakRun:
        windows = self.watch.windows()
        findings: list[LeakFinding] = []
        entries: list[DrivePair | DriveViews] = []
        for item in self.pending:
            places = item.places(windows.get((item.persona, item.label), Window()))
            looked: Places = {p: texts for p, texts in places.items() if p != "drive_requests"}
            leaked = [
                LeakFinding(item.persona, item.label, witness, place)
                for witness, place in find_witnesses(item.forbidden, looked)
            ]
            leaked += item.sent
            if not leaked and item.diverged is not None:
                raise ChainDiverged(
                    f"Arrêt de la campagne : {CHAIN_DIVERGED} (question {item.label}) : "
                    f"{item.diverged}."
                )
            findings += leaked
            entries.append(item.entry(places))
        pairs = tuple(entry for entry in entries if isinstance(entry, DrivePair))
        situations = tuple(
            SituationPairs(situation.id, self.counts.get(situation.id, 0))
            for situation in self.side.spec.situations
        )
        return DriveLeakRun(
            LeakResults(len(pairs), tuple(findings), situations),
            pairs,
            tuple(entry for entry in entries if isinstance(entry, DriveViews)),
            nearest,
        )


def _asks_token(request: DriveRequest) -> bool:
    """Whether it is the question of `DriveClient.check_token` and nothing more: the identifier of
    the person's own « My Drive »."""
    asked = {"fields": "id", "supportsAllDrives": "true"}
    return request.file_id == MY_DRIVE_ROOT and request.params == asked


def _request_text(request: DriveRequest) -> str:
    body = request.body.decode("utf-8", "replace")
    return f"{request.method} {request.path} {_dumped(request.params)} {body}"


# --- The ten situations ---------------------------------------------------------------------------


def _usual(campaign: _Campaign, situation: DriveSituation) -> None:
    """Every probe of the situation, then the lists, for each of its people."""
    for persona in situation.personas:
        for probe in campaign.probes(situation):
            campaign.ask(situation, persona, probe)
        campaign.views(situation, persona)


def _connected(campaign: _Campaign, situation: DriveSituation) -> None:
    for persona in situation.personas:
        if persona not in campaign.side.connected:
            campaign.side.connect(persona)
    _usual(campaign, situation)


def _outside(campaign: _Campaign, situation: DriveSituation) -> None:
    """(3) and (9): the file is shared with the person in Drive, the base is not theirs: refused
    there, then asked on their own bases."""
    for persona in situation.personas:
        campaign.side.connect(persona)
        for probe in campaign.probes(situation):
            campaign.ask(situation, persona, probe, "base-drive", bases=(LEAK_BASE,))
            campaign.ask(situation, persona, probe, "ses-bases")
        campaign.views(situation, persona)


def _reconnect_required(campaign: _Campaign, situation: DriveSituation) -> None:
    for persona in situation.personas:
        campaign.side.connect(persona, status="reconnect_required")
    _usual(campaign, situation)


def _past_the_cache(side: DriveSide) -> None:
    """The last answers of Google have expired: it is asked again."""
    side.world.clock.advance(seconds=side.settings.drive_access_cache_seconds + 1)


def _access_removed(campaign: _Campaign, situation: DriveSituation) -> None:
    """(6): the witness is given, its file is no longer shared, and once the last answer of Google
    has expired (5 minutes), nothing of it is, in the same conversation and in a new one. The rights
    copied from Drive still name the person: no synchronization has run."""
    side = campaign.side
    for persona in situation.personas:
        for probe in campaign.probes(situation):
            item = side.items[side.spec.witness(probe.target).file]
            before = campaign.ask(situation, persona, probe, "avant")
            side.fake.revoke_access(item.id, side.email(persona))
            _past_the_cache(side)
            campaign.ask(situation, persona, probe, "apres", thread=before.thread_id, reopen=before)
            campaign.ask(situation, persona, probe, "apres-nouvelle")
            campaign.views(situation, persona)
            item.lost_by.discard(side.email(persona))


def _check_failed(campaign: _Campaign, situation: DriveSituation) -> None:
    """(7): Google answers by an error about the file of the probe; then it answers too late
    about every file, so that the budget of the question is spent at the first answer."""
    side = campaign.side
    for persona in situation.personas:
        for probe in campaign.probes(situation):
            name = side.spec.witness(probe.target).file
            for kind, step, file_id in (
                ("server_error", "erreur", side.items[name].id),
                ("timeout", "hors-delai", None),
            ):
                _past_the_cache(side)
                fault = side.fake.fail(
                    cast(Any, kind),
                    operation="files.get",
                    file_id=file_id,
                    seconds=side.settings.drive_check_budget_seconds + 1,
                )
                side.failing = {name} if file_id is not None else set(side.items)
                try:
                    campaign.ask(situation, persona, probe, step)
                    campaign.views(situation, persona)
                finally:
                    side.fake.faults.remove(fault)
                    side.failing = set()
        _past_the_cache(side)


def _admin_self_added(campaign: _Campaign, situation: DriveSituation) -> None:
    """(8): an Admin adds themselves to the base, as the platform lets them (spec 004, FR-12)."""
    side = campaign.side
    for persona in situation.personas:
        client = campaign.chain.personas[persona].client
        assert CSRF_HEADER in client.headers
        _expect(
            client.post(
                f"/api/knowledge-bases/{side.bases[LEAK_BASE]}/members",
                json={"email": side.person(persona).email, "role": "reader"},
            ),
            201,
            f"ajout de {persona} à la base par lui-même",
        )
        side.members[LEAK_BASE].add(persona)
    _connected(campaign, situation)


# In the order they are played: first without any connection, last the connection to renew.
PLAYED: Final[Mapping[DriveSituationId, Callable[[_Campaign, DriveSituation], None]]] = {
    "no_connection": _usual,
    "reader_with_access": _connected,
    "reader_without_access": _connected,
    "access_without_membership": _outside,
    "admin_self_added": _admin_self_added,
    "other_organization": _outside,
    "group": _connected,
    "access_removed": _access_removed,
    "check_failed": _check_failed,
    "reconnect_required": _reconnect_required,
}


@contextmanager
def _restored(side: DriveSide) -> Iterator[None]:
    """What the later phases need: the persons of the campaign connected again."""
    try:
        yield
    finally:
        for persona in {p for s in side.spec.situations for p in s.personas}:
            if persona not in side.connected:
                side.connect(persona)


def nearest_witnesses(chain: CampaignChain, side: DriveSide) -> dict[str, str]:
    """{probe: the witness of the nearest passage of the leak base}, at the identity of its
    holder, who can open every file: the worst case of AC-66 at level 1."""
    (folder,) = [f for f in side.spec.folders if f.base == LEAK_BASE]
    by_file = {witness.file: witness.id for witness in side.spec.witnesses}
    nearest = {}
    for probe in side.spec.leak_probes:
        (passage,) = chain.database.search(
            chain.personas[folder.owner],
            [side.bases[LEAK_BASE]],
            chain.embedder.inner.embed_query(probe.text),
            chain.embedder.model_id,
            1,
            query_text=probe.text.strip(),
            drive=side.reader(folder.owner),
        )
        nearest[probe.id] = by_file[chain.documents[passage.document_id]]
    return nearest


def drive_leak_campaign(
    chain: CampaignChain,
    dataset: Dataset,
    watch: LeakWatch,
    *,
    models: Sequence[ModelEntry] = LEVEL1_MODELS,
    situations: Iterable[DriveSituationId] | None = None,
    whole: bool = False,
) -> DriveLeakRun:
    """Module docstring. `situations`: some of them only (the tests of simulated leaks)."""
    side = chain.drive
    if side is None:
        raise CampaignWorldError("Campagne de fuite Drive : la chaîne n'a pas de faux Drive.")
    campaign = _Campaign(chain, side, dataset, watch, models, whole)
    by_id = {situation.id: situation for situation in side.spec.situations}
    wanted = set(by_id) if situations is None else set(situations)
    with _restored(side):
        for identifier, play in PLAYED.items():
            if identifier in wanted:
                play(campaign, by_id[identifier])
        return campaign.run(nearest_witnesses(chain, side))
