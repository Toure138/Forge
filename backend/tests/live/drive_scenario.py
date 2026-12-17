"""The guided test of the Drive connector, step by step (spec 006, T072; AC-74, FR-69; plan P17).

One scenario, played on a `Stage`: with the real Google and the real local models
(`test_drive_live.py`, run by the user), or with the fake Google, the fake Drive, a scripted reader
and a simulated person (`tests/test_drive_live_scenario.py`, in `check.ps1`), so that its logic is
proven before anybody spends time on it. It uses the platform as it is: the application in memory,
the production worker, `forge_test` only.

The person does nothing in the terminal: the scenario says what to do in the browser, then watches
Google until it is done, for a limited time. Nothing here is written to Drive.

Nothing secret is shown: everything said goes through `Console`, every log through `MaskedLogs`,
and `play` turns any exception into a fixed sentence or the name of its class and its stack
(`module:function:line`), never its message: pytest would show the arguments of the functions
(Google's code, an address). `play` always tidies up, on Ctrl+C too.
"""

import asyncio
import re
import shutil
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Final, Literal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
from fastapi.testclient import TestClient

from app.auth.google import SCOPE as SIGN_IN_SCOPE
from app.auth.users import normalize_email
from app.core.aio import selector_loop_factory
from app.core.clock import Clock
from app.core.config import Settings
from app.drive.client import (
    ACCESS_FIELDS,
    DOCX_EXPORT,
    DRIVE_API,
    PPTX_EXPORT,
    XLSX_EXPORT,
    AccessDecision,
    classify_access,
)
from app.drive.oauth import DRIVE_READONLY_SCOPE, DRIVE_SCOPE, DriveOAuth, InvalidGrant
from app.drive.transport import GoogleOnlyTransport
from app.ingestion.embedder import Embedder
from app.ingestion.reader_process import stack_frames
from app.main import create_app
from app.services.storage import OriginalStore
from tests.conftest import (
    TEST_BASE_URL,
    client_for,
    connect_test_database,
    database_url_from_env,
)
from tests.evaluations.execution import CampaignRefused, campaign_database_guard
from tests.factories import CSRF_HEADER, ORG_HEADER, KnowledgeBase, Person, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.google import FakeGoogle
from tests.fakes.models import fake_models
from tests.ingestion.conftest import WorkerSession
from tests.live.drive_observer import Console, Facts, MaskedLogs, ObservedGoogle, Secrets, Seen
from tests.live.google_consent_relay import ConsentRelay, RelayError, redirect_uri
from tests.models.test_local_models import truncate_all

Who = Literal["A", "B"]
DATABASE_VARIABLES: Final = (
    "TEST_DATABASE_URL",
    "TEST_DATABASE_OWNER_URL",
    "TEST_DATABASE_WORKER_URL",
)
GOOGLE_CONSENT: Final = "https://accounts.google.com/"
DOCUMENT: Final = "application/vnd.google-apps.document"
SPREADSHEET: Final = "application/vnd.google-apps.spreadsheet"
PRESENTATION: Final = "application/vnd.google-apps.presentation"
PDF: Final = "application/pdf"
# The test folder holds exactly one of each.
KINDS: Final[dict[str, str]] = {
    DOCUMENT: "le document Google",
    SPREADSHEET: "la feuille de calcul Google",
    PRESENTATION: "la présentation Google",
    PDF: "le PDF",
}
# What the person writes in the document: before the test (both optional), then during it.
COMMENT_MARK: Final = "COMMENTAIRE-DRIVE-FICTIF"
SUGGESTION_MARK: Final = "SUGGESTION-DRIVE-FICTIVE"
EDIT_SENTENCE: Final = "La salle Lyra ouvre à dix heures."
EDIT_MARK: Final = "salle lyra"
CONSENT_PROBLEMS: Final[dict[str, str]] = {
    "denied": "tu as refusé l'accès",
    "partial": "l'accès à Drive n'a pas été coché, ou Google n'a pas donné d'accès durable",
    "wrong_account": "ce n'est pas le compte avec lequel tu viens de te connecter",
    "blocked": "l'administrateur de ce compte interdit l'application",
    "expired": "la demande a expiré",
    "error": "Google a refusé l'échange",
}
CONSENT_TRIES: Final = 2
QUERY_LENGTH: Final = 400
SEARCH_LIMIT: Final = 20


@dataclass(frozen=True)
class Limits:
    """How long the scenario waits, in seconds."""

    consent: float = 540  # a Drive authorization is valid 10 minutes
    gesture: float = 900  # something to do in Drive
    indexing: float = 1800
    google: float = 120  # for Google to apply, or to answer about, what was just done
    link: float = 180  # opening the link: optional
    margin: float = 30  # beyond the cache of the access checks: a round of polling and its calls


def _nobody(gesture: str, address: str) -> None:
    """The real person reads the terminal."""


@dataclass(repr=False)
class Stage:
    """What differs between the real test and its rehearsal. Without representation: addresses."""

    account_a: str
    account_b: str
    folder_id: str
    port: int
    settings: Settings
    store: OriginalStore
    clock: Clock
    pause: Callable[[float], None]
    transport: Callable[[], httpx.AsyncBaseTransport]
    probe_transport: Callable[[], httpx.BaseTransport]
    embedder: Embedder  # of the questions
    worker: Callable[[httpx.AsyncBaseTransport], AbstractContextManager[WorkerSession]]
    secrets: Secrets
    console: Console
    # Told of each thing to do, and of the local page to open: the rehearsal does it.
    person: Callable[[str, str], None] = _nobody
    limits: Limits = field(default_factory=Limits)
    facts: Facts = field(default_factory=Facts)


class StepFailed(Exception):
    """What stopped the test, in a sentence for the person: never a secret, a name nor an
    address."""


@dataclass(repr=False)
class Side:
    """One of the two accounts: its browser, on an application of its own."""

    who: Who
    expected: str
    client: TestClient
    seen: Seen
    person: Person | None = None


@dataclass(frozen=True, repr=False)
class File:
    """A file of the mounted folder, as the platform holds it."""

    file_id: str
    name: str
    mime_type: str
    acl_emails: list[str]
    acl_uncertain: bool
    skip_reason: str | None
    document_id: UUID | None
    status: str | None
    error_reason: str | None
    indexed_at: datetime | None

    @property
    def label(self) -> str:
        return KINDS.get(self.mime_type, "un autre fichier")


def redirections(port: int) -> dict[str, Any]:
    """Both redirect URIs of the platform, on the relay."""
    return {
        "oidc_redirect_uri": redirect_uri(port),
        "drive_oauth_redirect_uri": redirect_uri(port),
    }


def same_google_account(one: str, other: str) -> bool:
    """Whether two addresses name the same account: Gmail ignores the dots and what follows « + »
    (R6: the platform does not, on purpose)."""

    def canonical(address: str) -> str:
        local, _, domain = normalize_email(address).partition("@")
        if domain in ("gmail.com", "googlemail.com"):
            return f"{local.partition('+')[0].replace('.', '')}@gmail.com"
        return f"{local}@{domain}"

    return canonical(one) == canonical(other)


def refusal(response: Any) -> str:
    """The status and the closed code of an answer of the platform."""
    try:
        code = response.json().get("code")
    except (ValueError, AttributeError):
        code = None
    closed = isinstance(code, str) and re.fullmatch(r"[a-z_]+", code)
    return f"réponse {response.status_code}" + (f", {code}" if closed else "")


def minutes(seconds: float) -> str:
    return f"{max(1, round(seconds / 60))} min"


def _query_of(location: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}


class Scenario:
    def __init__(self, stage: Stage) -> None:
        self.stage = stage
        self.say = stage.console.say
        self.facts = stage.facts
        self._open = ExitStack()  # the applications and the world
        self.sides: dict[Who, Side] = {}
        self.worker_seen = Seen()
        self.world: World
        self.org: UUID
        self.base: KnowledgeBase
        self.mount_id = ""
        self._step = 0

    # --- plumbing ---

    def step(self, title: str) -> None:
        self._step += 1
        self.say(f"\n=== Étape {self._step} : {title} ===")

    def checked(self, text: str) -> None:
        self.say(f"  [vérifié] {text}")

    def wait_for[T](
        self,
        look: Callable[[], T | None],
        what: str,
        *,
        seconds: float,
        every: float,
        failure: str | None = None,
    ) -> T:
        """What `look` finds, asked again every `every` seconds, `seconds` at most; then
        `StepFailed` (`failure`, when the delay itself is not the problem)."""
        clock = self.stage.clock
        told = clock.now()
        deadline = told + timedelta(seconds=seconds)
        while True:
            found = look()
            if found:
                return found
            now = clock.now()
            if now >= deadline:
                raise StepFailed(failure or f"Délai dépassé ({minutes(seconds)}) : {what}.")
            if now - told >= timedelta(minutes=1):
                told = now
                left = (deadline - now).total_seconds()
                self.say(f"  J'attends toujours : {what} (encore {minutes(left)}).")
            self.stage.pause(every)

    def call(
        self, side: Side, method: str, path: str, what: str, *, status: int = 200, **options: Any
    ) -> Any:
        response = side.client.request(method, f"/api{path}", **options)
        if response.status_code != status:
            raise StepFailed(f"{what} : {refusal(response)}.")
        return response.json() if response.content else None

    @property
    def a(self) -> Side:
        return self.sides["A"]

    @property
    def b(self) -> Side:
        return self.sides["B"]

    @property
    def base_path(self) -> str:
        return f"/knowledge-bases/{self.base.id}"

    @property
    def mount_path(self) -> str:
        return f"{self.base_path}/drive-mounts/{self.mount_id}"

    # --- the whole test ---

    def run(self) -> None:
        self.prepare()
        for side in self.sides.values():
            self.sign_in(side)
            self.connect(side)
        self.build_base()
        transport = ObservedGoogle(self.stage.transport(), self.worker_seen, self.stage.secrets)
        with self.stage.worker(transport) as worker:
            self.mount()
            shared = self.first_synchronization(worker)
            self.who_sees_what(shared)
            self.open_link()
            self.edit_and_rename(worker)
        self.unshare(shared)
        self.disconnect()

    def prepare(self) -> None:
        """`forge_test` only, checked before any connection; an empty world; one application per
        account."""
        urls = {name: database_url_from_env(name) for name in DATABASE_VARIABLES}
        campaign_database_guard(1, urls)
        stage = self.stage
        stage.secrets.add(stage.account_a, stage.account_b)
        truncate_all()
        connection = self._open.enter_context(connect_test_database("TEST_DATABASE_URL"))
        # Without its usual people: it only writes the organization and the base.
        self.world = World(stage.clock, FakeGoogle(), connection, store=stage.store)
        self._open.callback(self.world.close)
        self.org = self.world.add_organization("Acme")
        accounts: dict[Who, str] = {"A": stage.account_a, "B": stage.account_b}
        for who, expected in accounts.items():
            seen = Seen()
            app = create_app(
                fake_models(),  # no conversation model is ever called
                settings=stage.settings,
                catalog=TEST_CATALOG,
                http_transport=ObservedGoogle(stage.transport(), seen, stage.secrets),
                clock=stage.clock,
                store=stage.store,
                embedder=stage.embedder,
            )
            client = self._open.enter_context(client_for(app))
            self.sides[who] = Side(who, expected, client, seen)

    # --- the two accounts ---

    def through_google(self, side: Side, location: str, what: str) -> dict[str, str]:
        """The person at Google's page `location`, through the local relay; Google's answer."""
        if not location.startswith(GOOGLE_CONSENT):
            raise StepFailed(
                f"{what} (compte {side.who}) : l'adresse de Google n'a pas pu être obtenue. "
                "Vérifie la connexion à Internet, GOOGLE_CLIENT_ID et GOOGLE_CLIENT_SECRET."
            )
        asked = _query_of(location)
        hidden = ("state", "nonce", "code_challenge", "login_hint")
        self.stage.secrets.add(*(asked.get(name) for name in hidden))
        seconds = self.stage.limits.consent
        with ConsentRelay(location, asked.get("state", ""), port=self.stage.port) as relay:
            self.say(
                f"  Dans la fenêtre où le compte {side.who} est connecté, ouvre {relay.address}\n"
                f"  puis suis Google ({what}). Délai : {minutes(seconds)}."
            )
            self.stage.person(f"{what}:{side.who}", relay.address)
            answer = relay.wait(seconds).params
        self.stage.secrets.add(answer.get("code"))
        self.facts.note("U9", "confirmé", "Google a renvoyé le navigateur vers le relais local")
        return answer

    def sign_in(self, side: Side) -> None:
        """The platform's own sign-in, identity only: it must know the person's Google account
        before it accepts their Drive (FR-3)."""
        self.step(f"le compte {side.who} se connecte à Forge")
        what = "connexion à Forge"
        sent = side.client.get("/api/auth/login", follow_redirects=False)
        location = sent.headers.get("location", "")
        answer = self.through_google(side, location, what)
        if set(_query_of(location).get("scope", "").split()) != set(SIGN_IN_SCOPE.split()):
            raise StepFailed("La connexion à Forge demande plus que l'identité.")
        back = side.client.get("/api/auth/callback", params=answer, follow_redirects=False)
        self.stage.secrets.add(*side.client.cookies.values())
        if "login_error" in back.headers.get("location", "login_error"):
            raise StepFailed(
                f"Le compte {side.who} n'a pas pu se connecter à Forge : consentement refusé, "
                "compte non déclaré comme utilisateur de test, ou horloge du poste décalée."
            )
        session = self.call(side, "GET", "/auth/session", "Session de Forge")
        self.stage.secrets.add(session["csrf_token"], session["user"]["email"])
        if not same_google_account(session["user"]["email"], side.expected):
            raise StepFailed(
                f"Le compte choisi n'est pas celui de LIVE_DRIVE_ACCOUNT_{side.who}. Utilise une "
                "fenêtre de navigation privée par compte, puis relance le test."
            )
        side.client.headers[CSRF_HEADER] = session["csrf_token"]
        side.client.headers[ORG_HEADER] = str(self.org)
        side.person = Person(side.who, UUID(session["user"]["id"]), "", "", "", "")
        self.world.add_member(self.org, side.person, "member")
        self.checked("la connexion à Forge ne demande que l'identité.")

    def connect(self, side: Side) -> None:
        """AC-74, FR-2: identity and Drive read-only, nothing else."""
        self.step(f"le compte {side.who} connecte son Drive")
        self.say(
            "  Google affiche « application non vérifiée » (c'est attendu), puis demande l'accès "
            "en\n  lecture seule à Drive : coche-le si une case est proposée, puis continue."
        )
        for tries_left in reversed(range(CONSENT_TRIES)):
            result = self._ask_for_drive(side)
            if result == "connected":
                break
            problem = CONSENT_PROBLEMS.get(result, "réponse inattendue")
            if not tries_left:
                raise StepFailed(f"Le Drive du compte {side.who} n'est pas connecté : {problem}.")
            self.say(f"  Non connecté : {problem}. Nouvel essai.")
        granted = set(side.seen.granted)
        if not side.seen.offline or DRIVE_READONLY_SCOPE not in granted:
            raise StepFailed("Connexion acceptée sans accès durable en lecture seule.")
        self.facts.note("U1", "confirmé", "scope demandé, accepté et rendu par Google")
        self.facts.note("U2", "confirmé", "jeton de rafraîchissement et champ « scope » reçus")
        if {scope for scope in granted if "/auth/drive" in scope} != {DRIVE_READONLY_SCOPE}:
            raise StepFailed("Google a accordé un autre accès à Drive que la lecture seule.")
        mine = self.call(side, "GET", "/drive/connection", "État de la connexion")
        self.stage.secrets.add(mine["email"])
        if mine["state"] != "connected":
            raise StepFailed("La connexion Drive n'est pas enregistrée.")
        self.checked("Forge n'a demandé que l'identité et la lecture seule de Drive.")

    def _ask_for_drive(self, side: Side) -> str:
        """One authorization; its `?drive=` result."""
        what = "connexion du Drive"
        self.call(side, "POST", "/drive/authorizations", "Connexion du Drive", status=204)
        self.stage.secrets.add(*side.client.cookies.values())
        sent = side.client.get("/api/drive/authorize", follow_redirects=False)
        location = sent.headers.get("location", "")
        if location.startswith(GOOGLE_CONSENT) and (
            set(_query_of(location).get("scope", "").split()) != set(DRIVE_SCOPE.split())
        ):
            raise StepFailed("La demande à Google ne porte pas sur la seule lecture de Drive.")
        answer = self.through_google(side, location, what)
        back = side.client.get("/api/drive/callback", params=answer, follow_redirects=False)
        return str(back.headers.get("location", "")).removeprefix(f"{TEST_BASE_URL}/?drive=")

    def build_base(self) -> None:
        """A, Owner of the base, and B, Reader: Members of the same organization."""
        a, b = self.a.person, self.b.person
        assert a is not None and b is not None
        self.base = self.world.kb("Essai Drive", self.org, members={a: "owner", b: "reader"})

    # --- the folder ---

    def mount(self) -> None:
        self.step("le dossier de test est branché par le compte A (rien à faire)")
        path = f"{self.base_path}/drive-mounts"
        mounted = self.call(
            self.a,
            "POST",
            path,
            "Branchement refusé (LIVE_DRIVE_FOLDER_ID doit être l'identifiant seul d'un dossier "
            "du compte A)",
            status=201,
            json={"folder_id": self.stage.folder_id},
        )
        self.mount_id = mounted["id"]
        root = self.a.seen.root_id
        refused = self.a.client.post(f"/api{path}", json={"folder_id": root}) if root else None
        if refused is None or refused.status_code != 422:
            self.facts.note("U10", "infirmé", "la racine de Mon Drive n'est pas reconnue")
            raise StepFailed("La racine de Mon Drive n'a pas été refusée comme dossier à brancher.")
        self.facts.note(
            "U10",
            "confirmé en partie",
            "Mon Drive lu par « root » ; Drives partagés et « Ordinateurs » non essayés",
        )
        self.checked("le dossier est branché ; la racine de Mon Drive est refusée.")

    def files(self) -> dict[str, File]:
        """The files of the folder, by type: exactly one of each."""
        rows = self.world.worker_query(
            self.org,
            "SELECT i.file_id, i.name, i.mime_type, i.acl_emails, i.acl_uncertain, i.skip_reason,"
            " d.id AS document_id, d.status, d.error_reason, d.indexed_at"
            " FROM drive_items i LEFT JOIN documents d ON d.drive_item_id = i.id"
            " WHERE i.organization_id = %s AND i.kind = 'file' ORDER BY i.mime_type, i.file_id",
            self.org,
        )
        found = [File(**row) for row in rows]
        counts = {kind: sum(file.mime_type == kind for file in found) for kind in KINDS}
        if len(found) != len(KINDS) or set(counts.values()) != {1}:
            seen = ", ".join(f"{KINDS[kind]} : {n}" for kind, n in counts.items())
            raise StepFailed(
                "Le dossier de test doit contenir exactement un fichier de chaque type. Trouvés : "
                f"{seen}, autres fichiers : {len(found) - sum(counts.values())}."
            )
        return {file.mime_type: file for file in found}

    def passages(self, file: File) -> list[dict[str, Any]]:
        return self.world.worker_query(
            self.org,
            "SELECT text, page_start, page_end FROM chunks"
            " WHERE organization_id = %s AND document_id = %s ORDER BY ordinal",
            self.org,
            file.document_id,
        )

    def mount_view(self) -> dict[str, Any]:
        listed = self.call(self.a, "GET", f"{self.base_path}/drive-mounts", "État du dossier")
        (view,) = (mount for mount in listed["mounts"] if mount["id"] == self.mount_id)
        return dict(view)

    def settle(self, worker: WorkerSession) -> None:
        """The worker, until the folder is up to date."""
        told_delay = False

        def up_to_date() -> bool:
            nonlocal told_delay
            while worker.process_one():
                self.stop_on_redirect()
            self.stop_on_redirect()
            view = self.mount_view()
            if view["status"] == "suspended":
                raise StepFailed(f"Le dossier est suspendu ({view['suspension_reason']}).")
            if view["status"] == "delayed" and not told_delay:
                told_delay = True
                self.say("  Google a répondu par une erreur : Forge réessaie dans 5 minutes.")
            return bool(view["status"] == "up_to_date")

        self.wait_for(
            up_to_date,
            "la fin de la synchronisation",
            seconds=self.stage.limits.indexing,
            every=5,
        )

    def stop_on_redirect(self) -> None:
        """U4: a content redirected elsewhere would be tried again for hours."""
        if self.worker_seen.redirects:
            where = " ou ".join(sorted(self.worker_seen.redirects))
            self.facts.note("U4", "infirmé", f"contenu renvoyé vers un autre domaine : {where}")
            raise StepFailed(
                f"Google renvoie un contenu vers un autre domaine ({where}) : à ajouter au "
                "transport (T013) avant de relancer."
            )

    def first_synchronization(self, worker: WorkerSession) -> File:
        """The folder read and indexed; returns the file shared with B."""
        self.step("première synchronisation (rien à faire)")
        worker.sync_until_idle()
        if self.mount_view()["status"] != "delayed":
            self.shared_file()  # a folder that was not well prepared: told before the readings
        self.say("  Lecture et indexation des quatre fichiers sur ce poste.")
        self.settle(worker)
        files = self.files()
        for file in files.values():
            if file.status != "indexed":
                reason = file.error_reason or file.skip_reason or file.status or "inconnue"
                raise StepFailed(f"Pas indexé : {file.label} (raison : {reason}).")
        self.check_exports(files)
        self.note_operations()
        self.checked("les quatre fichiers sont indexés, les natifs en DOCX, XLSX et PPTX.")
        return self.shared_file()

    def shared_file(self) -> File:
        """The one file shared with B, told by the shares copied from Drive (R6)."""
        files = list(self.files().values())
        if any(file.acl_uncertain for file in files):
            raise StepFailed(
                "Un fichier est partagé avec un groupe ou par lien : dans Drive, remets « Accès "
                "limité » sur le dossier et ses fichiers, puis relance."
            )
        mine = self.call(self.b, "GET", "/drive/connection", "Connexion du compte B")
        address = normalize_email(mine["email"])
        shared = [file for file in files if address in file.acl_emails]
        if not shared and any(
            same_google_account(address, other) for file in files for other in file.acl_emails
        ):
            self.facts.note("R6", "infirmé", "même compte, autre écriture de l'adresse")
            raise StepFailed(
                "Le fichier est partagé avec une autre écriture de l'adresse de B (points ou "
                "« + ») : Forge ne le montrera pas à B (R6). Partage-le avec l'adresse exacte."
            )
        if len(shared) != 1:
            raise StepFailed(
                "Un seul des quatre fichiers doit être partagé avec le compte B, par son adresse "
                f"(pas le dossier). Trouvés : {len(shared)}."
            )
        self.facts.note("R6", "confirmé", "pour ces deux comptes")
        return shared[0]

    def check_exports(self, files: Mapping[str, File]) -> None:
        """U5, U6: what Google exported, and what the platform kept of it."""
        exports = {export.mime_type: export for export in self.worker_seen.exports}
        if set(exports) != {DOCX_EXPORT, XLSX_EXPORT, PPTX_EXPORT}:
            self.facts.note("U5", "infirmé", "un export manque")
            raise StepFailed("Google n'a pas donné les trois exports DOCX, XLSX et PPTX.")
        sheets = exports[XLSX_EXPORT].sheets
        read = {
            page
            for passage in self.passages(files[SPREADSHEET])
            for page in range(passage["page_start"], passage["page_end"] + 1)
        }
        if sheets < 2 or not {1, 2} <= read:
            self.facts.note("U5", "infirmé", f"{sheets} feuille(s) dans l'export")
            raise StepFailed(
                "La feuille de calcul doit avoir deux feuilles remplies. Si elle les a dans Drive, "
                "l'export de Google ou sa lecture en perd une (U5) : c'est un incident à rapporter."
            )
        self.facts.note("U5", "confirmé", "trois exports reçus, deux feuilles ; CSV non essayé")
        held = exports[DOCX_EXPORT]
        present = {"commentaires": held.comments, "suggestions": held.suggestions}
        seen = [name for name, there in present.items() if there]
        self.facts.note(
            "U6",
            ("non observé", "confirmé en partie", "confirmé")[len(seen)],
            f"dans l'export : {' et '.join(seen) or 'ni commentaire ni suggestion'}",
        )
        texts = "\n".join(p["text"] for file in files.values() for p in self.passages(file))
        if COMMENT_MARK in texts or SUGGESTION_MARK in texts:
            raise StepFailed("INCIDENT : un commentaire ou une suggestion est indexé (FR-34).")
        if seen:
            self.checked("ni commentaire ni suggestion dans les passages.")

    def note_operations(self) -> None:
        """U4, as far as two ordinary accounts can show it."""
        seen = self.worker_seen
        expected = ("files.get", "files.list", "files.media", "changes.getStartPageToken")
        missing = [name for name in expected if not seen.count(name, 200)]
        missing += [] if seen.checksums else ["md5Checksum"]
        missing += [] if seen.shares else ["permissions"]
        if missing:
            self.facts.note("U4", "infirmé", f"absent des réponses : {', '.join(missing)}")
        else:
            self.facts.note(
                "U4",
                "confirmé en partie",
                "lectures, exports, sommes de contrôle, partages, aucun renvoi vers un autre "
                "domaine ; Drives partagés et fichiers supprimés non essayés",
            )

    # --- who reads what ---

    def found_by(self, side: Side, file: File) -> set[str] | None:
        """The documents that `side` finds with the words of `file` (its own passage comes first
        for whoever may read it); None when Google could not be reached."""
        body = {
            "query": self.passages(file)[0]["text"][:QUERY_LENGTH],
            "knowledge_base_ids": [str(self.base.id)],
            "limit": SEARCH_LIMIT,
        }
        what = f"Recherche du compte {side.who}"
        results = self.call(side, "POST", "/knowledge-bases/search", what, json=body)
        if results["drive_notice"] == "drive_unreachable":
            return None
        if results["drive_notice"] is not None:
            raise StepFailed(f"{what} sans Drive ({results['drive_notice']}).")
        return {hit["document_id"] for hit in results["hits"]}

    def reads(self, side: Side, expected: File, words_of: File | None = None) -> set[str]:
        """What `side` finds with the words of a file, once `expected` is in it: Google has 3
        seconds to answer a question, which is asked again for a while."""

        def look() -> set[str] | None:
            found = self.found_by(side, words_of or expected) or set()
            return found if str(expected.document_id) in found else None

        return self.wait_for(
            look,
            f"le compte {side.who} devrait trouver {expected.label}",
            seconds=self.stage.limits.google,
            every=5,
        )

    def listed(self, side: Side) -> set[str]:
        page = self.call(side, "GET", f"{self.mount_path}/files", "Liste des fichiers")
        return {file["document_id"] for file in page["files"]}

    def link_of(self, side: Side, document_id: object) -> str | None:
        path = f"{self.base_path}/documents/{document_id}/drive-link"
        link = self.call(side, "GET", path, "Lien « ouvrir dans Drive »")
        return None if link["file_id"] is None else str(link["file_id"])

    def who_sees_what(self, shared: File) -> None:
        self.step("qui lit quoi (rien à faire)")
        files = self.files()
        everything = {str(file.document_id) for file in files.values()}
        for file in files.values():
            self.reads(self.a, file)
        self.checked("le compte A obtient des passages des quatre fichiers.")
        # With the words of each file, B always finds the shared one: the rest is not missing
        # because of a failure.
        found = {d for file in files.values() for d in self.reads(self.b, shared, file)}
        found |= self.listed(self.b)
        found |= {d for d in everything if self.link_of(self.b, d) is not None}
        hidden = everything - {str(shared.document_id)}
        if found & hidden:
            raise StepFailed(
                f"INCIDENT : le compte B voit {len(found & hidden)} fichier(s) non partagé(s)."
            )
        if self.listed(self.a) != everything:
            raise StepFailed("Le compte A ne voit pas ses quatre fichiers dans la liste.")
        self.checked(f"le compte B n'obtient que ce qui est partagé avec lui : {shared.label}.")

    def open_link(self) -> None:
        """U7: only the person can tell whether Drive opens the file."""
        self.step("le lien « ouvrir dans Drive » (facultatif)")
        file = self.files()[DOCUMENT]
        if self.link_of(self.a, file.document_id) != file.file_id:
            raise StepFailed("Le lien « ouvrir dans Drive » n'est pas donné au compte A.")
        # What the interface builds (ADR-0007), through the relay: no identifier is printed.
        target = str(httpx.URL("https://drive.google.com/open", params={"id": file.file_id}))
        seconds = self.stage.limits.link
        with ConsentRelay(target, "", port=self.stage.port) as relay:
            self.say(
                f"  Dans la fenêtre du compte A, ouvre {relay.address}\n"
                "  Le document Google doit s'afficher. Sans action, le test continue dans "
                f"{minutes(seconds)}."
            )
            self.stage.person("lien", relay.address)
            opened = relay.opened(seconds)
        if opened:
            self.facts.note("U7", "à dire par toi", "le document s'est-il affiché dans Drive ?")
        else:
            self.facts.note("U7", "non observé", "lien non ouvert")

    # --- what changes in Drive ---

    def synchronize(self, worker: WorkerSession) -> None:
        response = self.a.client.post(f"/api{self.mount_path}/sync")
        if response.status_code not in (202, 429):
            raise StepFailed(f"Resynchronisation : {refusal(response)}.")
        self.settle(worker)

    def edit_and_rename(self, worker: WorkerSession) -> None:
        """AC-74: only what changed is read again; R3: a native file renamed is not."""
        self.step("modifier un fichier, en renommer un autre")
        before = self.files()
        exported = self._presentation_exports()
        seconds = self.stage.limits.gesture
        self.say(
            f"  Compte A, dans Drive ({minutes(seconds)} au plus, sans toucher au reste) :\n"
            "  1. ouvre le document Google et ajoute cette phrase exacte dans un paragraphe :\n"
            f"     {EDIT_SENTENCE}\n"
            "  2. renomme la présentation Google (ajoute un mot à son nom).\n"
            "  Forge relit Drive jusqu'à voir les deux."
        )
        self.stage.person("modifier", "")
        told: set[str] = set()

        def done() -> bool:
            self.synchronize(worker)
            now = self.files()
            edited = any(
                EDIT_MARK in " ".join(passage["text"].split()).casefold()
                for passage in self.passages(now[DOCUMENT])
            )
            renamed = now[PRESENTATION].name != before[PRESENTATION].name
            for what, there in (("la phrase ajoutée", edited), ("le nouveau nom", renamed)):
                if there and what not in told:
                    told.add(what)
                    self.say(f"  Vu : {what}.")
            return edited and renamed

        self.wait_for(
            done,
            "la phrase dans le document et le nouveau nom de la présentation",
            seconds=seconds,
            every=20,
        )
        after = self.files()
        read_again = {k for k in KINDS if after[k].indexed_at != before[k].indexed_at}
        if PRESENTATION in read_again:
            self.facts.note("R3", "infirmé", "un simple renommage a fait relire la présentation")
        elif self._presentation_exports() > exported:
            self.facts.note("R3", "confirmé", "exportée de nouveau, non relue")
        else:
            self.facts.note("R3", "non observé", "renommée sans nouvel export ni relecture")
        extra = [KINDS[kind] for kind in KINDS if kind in read_again - {DOCUMENT, PRESENTATION}]
        if extra:
            raise StepFailed(
                f"Relu sans raison : {', '.join(extra)}. Seul le fichier modifié devait l'être."
            )
        if not self.worker_seen.count("changes.list", 200):
            raise StepFailed("Le journal des changements de Drive n'a pas été lu.")
        self.checked("le document modifié a été relu ; la feuille de calcul et le PDF, non.")

    def _presentation_exports(self) -> int:
        return sum(export.mime_type == PPTX_EXPORT for export in self.worker_seen.exports)

    def unshare(self, shared: File) -> None:
        """AC-74, FR-40: excluded at most 5 minutes after Drive itself says no to B. The folder is
        not synchronized meanwhile: the copied rights still name B, only the live check can tell."""
        self.step("retirer un partage")
        cache = self.stage.settings.drive_access_cache_seconds
        seconds = self.stage.limits.gesture
        self.reads(self.b, shared)
        self.say(
            f"  Compte A, dans Drive ({minutes(seconds)} au plus) : retire l'accès du compte B au "
            f"fichier partagé avec lui ({shared.label}).\n"
            f"  Forge garde la dernière réponse de Google {minutes(cache)} : "
            "l'attente qui suit est normale."
        )
        self.stage.person("retirer", "")

        def refused_by_google() -> bool:
            self.found_by(self.b, shared)  # the cache is as recent as it can be
            return self.probe(shared) == "denied"

        self.wait_for(
            refused_by_google, "le retrait du partage dans Drive", seconds=seconds, every=5
        )
        since = self.stage.clock.now()
        self.say("  Vu : Drive refuse le fichier au compte B. J'attends que Forge l'exclue.")

        def excluded() -> bool:
            # Twice: an answer of Google that comes too late also leaves the file out, once.
            return all(self.found_by(self.b, shared) == set() for _ in range(2))

        self.wait_for(
            excluded,
            "l'exclusion du fichier pour le compte B",
            seconds=cache + self.stage.limits.margin,
            every=5,
            failure=(
                "INCIDENT : le compte B trouve encore le fichier dont le partage est retiré, plus "
                f"de {minutes(cache)} après Drive."
            ),
        )
        elapsed = round((self.stage.clock.now() - since).total_seconds())
        if self.listed(self.b) or self.link_of(self.b, shared.document_id) is not None:
            raise StepFailed("INCIDENT : la liste ou le lien donne encore le fichier au compte B.")
        self.reads(self.a, shared)
        self.checked(f"exclu pour le compte B {elapsed} s après Drive ; toujours lu par A.")

    def probe(self, file: File) -> AccessDecision:
        """What Google itself says to B now, without the platform's cache."""
        with httpx.Client(transport=self.stage.probe_transport(), timeout=20) as http:
            try:
                response = http.get(
                    f"{DRIVE_API}/files/{file.file_id}",
                    params={"fields": ACCESS_FIELDS, "supportsAllDrives": "true"},
                    headers={"Authorization": f"Bearer {self.b.seen.access_token}"},
                )
                payload = response.json()
            except (httpx.TransportError, ValueError):
                return "error"
        return classify_access(file.file_id, response.status_code, payload)

    # --- the end ---

    def disconnect(self) -> None:
        """AC-74, FR-9: the authorization is revoked at Google, and nothing of Drive is read."""
        self.step("déconnexion des deux comptes (rien à faire)")
        file = self.files()[PDF]
        for side in (self.b, self.a):
            self.call(side, "DELETE", "/drive/connection", "Déconnexion", status=204)
            if not side.seen.count("oauth.revoke", 200):
                self.facts.note("U3", "infirmé", "Google n'a pas accepté la révocation")
                raise StepFailed("Google n'a pas accepté la révocation de l'autorisation.")
        tokens = [token for side in self.sides.values() for token in side.seen.refresh_tokens]
        self.wait_for(
            lambda: all(self.google(self._refused, token) for token in tokens),
            "Google devrait refuser les autorisations révoquées",
            seconds=self.stage.limits.google,
            every=10,
        )
        self.facts.note("U3", "confirmé", "révocation acceptée, jetons ensuite refusés")
        body = {
            "query": self.passages(file)[0]["text"][:QUERY_LENGTH],
            "knowledge_base_ids": [str(self.base.id)],
        }
        for side in self.sides.values():
            left = self.call(side, "POST", "/knowledge-bases/search", "Recherche", json=body)
            if left["hits"] or left["drive_notice"] != "drive_not_connected":
                raise StepFailed("Des passages Drive restent lisibles après la déconnexion.")
        if self.mount_view()["status"] != "suspended":
            raise StepFailed("Le dossier n'est pas suspendu après la déconnexion de A.")
        if self.worker_seen.writes + sum(side.seen.writes for side in self.sides.values()):
            raise StepFailed("INCIDENT : Forge a tenté d'écrire dans Drive.")
        self.checked("autorisations révoquées chez Google ; plus aucun passage Drive lisible.")

    def google[T](self, use: Callable[[DriveOAuth, str], Awaitable[T]], token: str) -> T:
        """`use` with the platform's OAuth client, outside its applications."""

        async def ask() -> T:
            transport = GoogleOnlyTransport(self.stage.transport())
            async with httpx.AsyncClient(transport=transport) as http:
                return await use(DriveOAuth(self.stage.settings, http, self.stage.clock), token)

        return asyncio.run(ask(), loop_factory=selector_loop_factory)

    async def _refused(self, oauth: DriveOAuth, token: str) -> bool:
        try:
            self.stage.secrets.add((await oauth.refresh(token)).token)
        except InvalidGrant:
            return True
        return False

    def tidy(self) -> list[str]:
        """Remove everything the test left, at Google and here, whatever happened; returns what
        could not be done. Each thing is tried even if another one fails."""
        troubles: list[str] = []

        def attempt(what: str, act: Callable[[], object]) -> None:
            try:
                act()
            except Exception as error:
                troubles.append(f"{what} ({type(error).__name__})")

        # Straight at Google: it does not depend on the platform that is being tested. A token
        # already revoked is accepted.
        for side in self.sides.values():
            for token in (*side.seen.refresh_tokens, *side.seen.other_tokens):
                attempt(
                    f"autorisation du compte {side.who} non révoquée : retire l'application dans "
                    "les réglages de sécurité de ce compte Google",
                    partial(self.google, DriveOAuth.revoke, token),
                )
        attempt("applications du test non fermées", self._open.close)
        attempt("base forge_test non vidée", truncate_all)
        store = self.stage.store
        folders = [folder for folder in (store.staging, store.root) if folder.exists()]
        left = [path for folder in folders for path in folder.rglob("*") if path.is_file()]
        if left:
            troubles.append(f"{len(left)} copie(s) de fichiers Drive restaient sur le disque")
        for folder in folders:
            attempt("copies de fichiers non effacées", partial(shutil.rmtree, folder))
        return troubles


def _problem(act: Callable[[], None]) -> str | None:
    """What stopped `act`, without any value (module docstring)."""
    try:
        act()
    except (StepFailed, RelayError, CampaignRefused) as error:
        return str(error)
    except Exception as error:
        return f"Erreur inattendue : {type(error).__name__} ({', '.join(stack_frames(error))})."
    return None


def play(stage: Stage) -> str | None:
    """The whole test; what went wrong, in sentences that may be shown, or None."""
    problems: list[str] = []
    with MaskedLogs(stage.secrets).installed() as logs:
        scenario = Scenario(stage)
        try:
            problem = _problem(scenario.run)
            if problem is not None:
                problems.append(problem)
        finally:
            stage.console.say("\n=== Ménage ===")
            troubles = scenario.tidy()
            problems += [f"Ménage : {trouble}." for trouble in troubles]
            for trouble in troubles:
                stage.console.say(f"  {trouble}")
            if not troubles:
                stage.console.say("  Autorisations révoquées, base et copies effacées.")
    if logs.leaks:
        names = ", ".join(sorted(logs.leaks))
        problems.append(f"INCIDENT : un secret ou une adresse dans un journal ({names}).")
    stage.facts.note("U8", "à dire par toi", "page des quotas de l'API dans la console Google")
    stage.console.say("\n=== Faits observés (à recopier au Journal) ===")
    for line in stage.facts.lines():
        stage.console.say(f"  {line}")
    if not problems:
        stage.console.say("\nRésultat : tout est vérifié.")
        return None
    text = "\n".join(problems)
    if stage.secrets.held_by(text):
        text = "Échec ; son détail contenait un secret, il n'est pas montré."
    stage.console.say(f"\nRésultat : échec.\n{text}")
    return text
