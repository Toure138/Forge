"""The rehearsal of the live Drive test (spec 006, T072; FR-69): the scenario that
`tests/live/test_drive_live.py` plays with the real Google, played here in `check.ps1` with the
fake Google, the fake Drive, a scripted reader and a simulated person. The relay is the real one,
on the loopback; the application, the worker and `forge_test` too.

It proves the logic of the test: that it passes when everything is right, that it fails, and says
it, when the platform leaks or when nobody acts, that it shows no secret nor address, and that it
always tidies up. It says nothing of the real Google (facts U1 to U10).
"""

import hashlib
import http.client
import io
import logging
import re
import zipfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.ingestion import drive_fetch, ooxml_annotations
from app.ingestion.reader import Block, ParsedDocument
from app.services import drive_access, search
from app.services.storage import OriginalStore
from tests.conftest import database_url_from_env, drive_test_settings, live_row_counts
from tests.corpus.drive import generate_corpus as corpus
from tests.evaluations.chain import campaign_worker
from tests.fakes.clock import FakeClock
from tests.fakes.drive import (
    DOCUMENT,
    DOCX,
    PPTX,
    PRESENTATION,
    SPREADSHEET,
    XLSX,
    DriveItem,
    FakeDrive,
)
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.google import DRIVE_READONLY, USERINFO_EMAIL, FakeGoogle, GoogleAccount
from tests.fakes.provider_server import FakeProviderServer
from tests.fakes.reader import FakeReader
from tests.live import drive_observer
from tests.live.drive_observer import (
    MASKED,
    Console,
    Facts,
    MaskedLogs,
    ObservedGoogle,
    Secrets,
    Seen,
)
from tests.live.drive_scenario import (
    EDIT_SENTENCE,
    Limits,
    Stage,
    play,
    redirections,
    same_google_account,
)
from tests.live.test_drive_live import LiveDrive, why_not

A = GoogleAccount("sub-compte-a", "essai.quetzal.a@gmail.com", "Compte A")
B = GoogleAccount("sub-compte-b", "essai.wombat.b@gmail.com", "Compte B")
INTRUDER = GoogleAccount("sub-autre", "ornithorynque@gmail.com", "Autre")


def edited_docx(package: bytes) -> bytes:
    """The export of the document once the sentence is added to it."""
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as old, zipfile.ZipFile(output, "w") as new:
        for entry in old.infolist():
            data = old.read(entry)
            if entry.filename == "word/document.xml":
                data = data.replace(b"Un badge perdu", EDIT_SENTENCE.encode() + b" Un badge perdu")
            new.writestr(entry.filename, data)
    return output.getvalue()


def read_as(text: str, *pages: int) -> ParsedDocument:
    kind = "page" if pages else "none"
    blocks = tuple(Block("paragraph", f"{text} {page}", page=page) for page in pages or (None,))
    return ParsedDocument(blocks, len(pages), kind)


class Rehearsal:
    """The test folder in the fake Drive, and the person: `person` does in the browser and in
    Drive what the scenario asks, unless it is told to do something else (`instead`)."""

    def __init__(self, google: FakeGoogle, drive: FakeDrive, clock: FakeClock, tmp: Path) -> None:
        self.google, self.drive, self.clock = google, drive, clock
        self.instead: dict[str, Callable[[str], object]] = {}
        self.said: list[str] = []
        self.asked: list[str] = []
        self.secrets = Secrets()
        self.store = OriginalStore(tmp / "originals", tmp / "staging")
        self.folder = drive.add_folder("Dossier zorglub", owner=A.email)

        def native(name: str, mime_type: str, export: str) -> DriveItem:
            return drive.add_file(
                corpus.DRIVE_NAMES[name],
                parent=self.folder.id,
                mime_type=mime_type,
                exports={export: corpus.read(name)},
            )

        self.document = native(corpus.BADGES_DOCX, DOCUMENT, DOCX)
        self.slides = native(corpus.SLIDES_PPTX, PRESENTATION, PPTX)
        self.tariffs = native(corpus.TARIFFS_XLSX, SPREADSHEET, XLSX)
        self.contract = drive.add_file(
            "Contrat-cadre.pdf",
            parent=self.folder.id,
            content=corpus.read(corpus.CONTRACT_PDF),
        )
        drive.share(self.tariffs.id, user=B.email)
        self.edited = edited_docx(corpus.read(corpus.BADGES_DOCX))

        def exported(package: bytes) -> str:
            return hashlib.sha256(ooxml_annotations.strip(package)).hexdigest()

        def ordinary(name: str) -> str:
            return hashlib.sha256(corpus.read(name)).hexdigest()

        self.reader = FakeReader(
            {
                exported(corpus.read(corpus.BADGES_DOCX)): read_as("Remise des badges au site"),
                exported(self.edited): read_as(f"Remise des badges au site. {EDIT_SENTENCE}"),
                exported(corpus.read(corpus.SLIDES_PPTX)): read_as("Bilan trimestriel", 1, 2, 3),
                exported(corpus.read(corpus.TARIFFS_XLSX)): read_as("Prix et remises", 1, 2),
                ordinary(corpus.CONTRACT_PDF): read_as("Maintenance et préavis", 1, 2, 3, 4),
                ordinary(corpus.CONTRACT_V2_PDF): read_as("Maintenance et préavis deux", 1),
            }
        )

    # --- the person ---

    def consent(self, address: str, account: GoogleAccount, **consent: object) -> None:
        """The browser: the local page, Google's consent page, then back to the relay."""
        location = self.browse(address, "/").getheader("location") or ""
        params = self.google.consent(location, account, **consent)  # type: ignore[arg-type]
        query = httpx.QueryParams({**params, "scope": "openid", "authuser": "0"})
        assert self.browse(address, f"/callback?{query}").status == 200

    @staticmethod
    def browse(address: str, path: str) -> http.client.HTTPResponse:
        port = urlsplit(address).port
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("GET", path, headers={"Host": f"localhost:{port}"})
        response = connection.getresponse()
        response.read()
        connection.close()
        return response

    def edit(self) -> None:
        self.drive.set_export(self.document.id, DOCX, self.edited)
        self.drive.rename(self.slides.id, "Présentation renommée")

    def person(self, gesture: str, address: str) -> None:
        self.asked.append(gesture)
        self.clock.advance(seconds=30)  # what a person does takes time
        if gesture in self.instead:
            self.instead[gesture](address)
        elif gesture.endswith((":A", ":B")):
            self.consent(address, A if gesture.endswith(":A") else B)
        elif gesture == "lien":
            assert self.browse(address, "/").status == 302
        elif gesture == "modifier":
            self.edit()
        elif gesture == "retirer":
            self.drive.unshare(self.tariffs.id, B.email)

    # --- the stage ---

    def play(self, *, limits: Limits | None = None) -> str | None:
        configured = drive_test_settings(
            **redirections(8765),
            database_worker_url=database_url_from_env("TEST_DATABASE_WORKER_URL"),
            drive_manual_sync_min_interval_seconds=1,
        )
        embedder = FakeEmbedder()
        worker = partial(
            campaign_worker,
            1,
            configured,
            store=self.store,
            reader=self.reader,
            embedder=embedder,
            clock=self.clock,
            tick_seconds=0.01,
        )
        return play(
            Stage(
                account_a=A.email,
                account_b=B.email,
                folder_id=self.folder.id,
                port=0,
                settings=configured,
                store=self.store,
                clock=self.clock,
                pause=lambda seconds: self.clock.advance(seconds=max(seconds, 30)),  # fewer rounds
                transport=lambda: httpx.MockTransport(self.drive.handler),
                probe_transport=lambda: httpx.MockTransport(self.drive.handler),
                embedder=embedder,
                worker=lambda transport: worker(drive_transport=transport),
                secrets=self.secrets,
                console=Console(self.secrets, self.said.append),
                person=self.person,
                limits=limits or Limits(consent=20),
            )
        )

    @property
    def output(self) -> str:
        return "\n".join(self.said)

    def assert_tidy(self) -> None:
        """Nothing left at Google, in `forge_test` nor on the disk, and no write to Drive."""
        assert [token for token in self.google.issued_refresh_tokens if self.usable(token)] == []
        counts = live_row_counts()
        assert {t: n for t, n in counts.items() if n and t != "alembic_version"} == {}
        assert not self.store.staging.exists() and not self.store.root.exists()
        assert self.drive.writes == []

    def usable(self, token: str) -> bool:
        form = {
            "grant_type": "refresh_token",
            "refresh_token": token,
            "client_id": self.google.client_id,
            "client_secret": self.google.client_secret,
        }
        request = httpx.Request("POST", "https://oauth2.googleapis.com/token", data=form)
        return self.google.handler(request).status_code == 200

    def assert_hidden(self, *texts: str | None) -> None:
        """No token, code, `state`, verifier, address nor name of Drive in what was shown."""
        shown = "\n".join(text or "" for text in (self.output, *texts)).casefold()
        states = [r[k] for r in self.google.authorization_requests for k in ("state", "nonce")]
        names = [item.name for item in self.drive.items.values() if item.name != "My Drive"]
        hidden = [*self.google.issued_secrets(), *states, *names, self.folder.id]
        hidden += [A.email, B.email, INTRUDER.email, self.google.client_secret]
        assert len(hidden) > 10
        assert [value for value in hidden if value.casefold() in shown] == []


@pytest.fixture
def rehearsal(
    clean_db: None,
    fake_google: FakeGoogle,
    fake_drive: FakeDrive,
    clock: FakeClock,
    tmp_path: Path,
) -> Rehearsal:
    return Rehearsal(fake_google, fake_drive, clock, tmp_path)


def test_the_whole_scenario_passes(
    rehearsal: Rehearsal, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    """AC-74, played with the fakes: every step is done, each person asked for each thing once,
    the facts are told, nothing is shown nor left."""
    caplog.set_level(logging.DEBUG)

    assert rehearsal.play() is None, rehearsal.output

    assert rehearsal.asked == [
        "connexion à Forge:A",
        "connexion du Drive:A",
        "connexion à Forge:B",
        "connexion du Drive:B",
        "lien",
        "modifier",
        "retirer",
    ]
    output = rehearsal.output
    for verified in (
        "Forge n'a demandé que l'identité et la lecture seule de Drive.",
        "les quatre fichiers sont indexés",
        "le compte B n'obtient que ce qui est partagé avec lui : la feuille de calcul Google.",
        "le document modifié a été relu ; la feuille de calcul et le PDF, non.",
        "autorisations révoquées chez Google",
    ):
        assert verified in output
    excluded = re.search(r"exclu pour le compte B (\d+) s après Drive", output)
    assert excluded and 200 <= int(excluded[1]) <= 300  # the cache was still warm, never longer
    for fact, verdict in {
        "U1": "CONFIRMÉ",
        "U4": "CONFIRMÉ EN PARTIE",
        "U6": "CONFIRMÉ",
        "U7": "À DIRE PAR TOI",
        "R3": "CONFIRMÉ",
    }.items():
        assert f"{fact:<4}{verdict} :" in output
    assert "INFIRMÉ" not in output and MASKED not in output
    out, err = capfd.readouterr()
    rehearsal.assert_hidden(out, err, caplog.text)
    rehearsal.assert_tidy()


def leak_to_everyone(patch: pytest.MonkeyPatch, _: Rehearsal) -> None:
    """The platform forgets both protections of the Drive files."""

    async def allowed(self: drive_access.LiveChecks, file_ids: list[str]) -> dict[str, bool]:
        decided = dict.fromkeys(file_ids, True)
        self._decided.update(decided)  # what `allowed` reads
        return decided

    patch.setattr(search, "names_reader", lambda drive: search.tables.documents.c.id.is_not(None))
    patch.setattr(drive_access.LiveChecks, "check", allowed)


def read_everything_again(_: pytest.MonkeyPatch, rehearsal: Rehearsal) -> None:
    """Another file than the document changed."""

    def edit(address: str) -> None:
        rehearsal.edit()
        rehearsal.drive.set_content(rehearsal.contract.id, corpus.read(corpus.CONTRACT_V2_PDF))

    rehearsal.instead["modifier"] = edit


def unstable_fingerprint(patch: pytest.MonkeyPatch, rehearsal: Rehearsal) -> None:
    """R3: each export of a native file looks new."""
    drawn = iter(range(100))
    patch.setattr(
        drive_fetch, "package_fingerprint", lambda path, *, max_entries: f"{next(drawn):064x}"
    )


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        (leak_to_everyone, "INCIDENT : le compte B voit 3 fichier(s) non partagé(s)."),
        (read_everything_again, "Relu sans raison : le PDF."),
    ],
    ids=["leak", "read-again"],
)
def test_a_fault_of_the_platform_fails_the_test(
    rehearsal: Rehearsal,
    monkeypatch: pytest.MonkeyPatch,
    fault: Callable[[pytest.MonkeyPatch, Rehearsal], None],
    expected: str,
) -> None:
    """The test can fail: a leak, a file read again for nothing."""
    fault(monkeypatch, rehearsal)
    problem = rehearsal.play()
    assert problem is not None and expected in problem
    monkeypatch.undo()
    rehearsal.assert_hidden(problem)
    rehearsal.assert_tidy()


def test_a_removed_share_still_served_is_an_incident(
    rehearsal: Rehearsal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-74: the platform keeps Google's old answer longer than it says."""
    real = drive_access.LiveChecks.check
    answers: dict[str, bool] = {}

    async def for_ever(self: drive_access.LiveChecks, file_ids: list[str]) -> dict[str, bool]:
        email = self._reader.email
        for file_id, allowed in (await real(self, file_ids)).items():
            answers[f"{email}{file_id}"] = answers.get(f"{email}{file_id}") or allowed
        kept = {file_id: answers[f"{email}{file_id}"] for file_id in file_ids}
        self._decided.update(kept)  # what `allowed` reads
        return kept

    monkeypatch.setattr(drive_access.LiveChecks, "check", for_ever)
    problem = rehearsal.play()
    assert problem is not None
    assert "INCIDENT : le compte B trouve encore le fichier" in problem
    monkeypatch.undo()
    rehearsal.assert_tidy()


def test_an_unstable_fingerprint_is_a_fact_not_a_failure(
    rehearsal: Rehearsal, monkeypatch: pytest.MonkeyPatch
) -> None:
    unstable_fingerprint(monkeypatch, rehearsal)
    assert rehearsal.play() is None, rehearsal.output
    assert "R3  INFIRMÉ :" in rehearsal.output


@pytest.mark.parametrize(
    ("gesture", "limits", "expected"),
    [
        ("connexion du Drive:B", Limits(consent=0.2), "Personne n'est revenu de Google à temps"),
        ("modifier", Limits(consent=20, gesture=60), "Délai dépassé (1 min)"),
        ("retirer", Limits(consent=20, gesture=60), "le retrait du partage dans Drive"),
    ],
)
def test_nobody_acts(rehearsal: Rehearsal, gesture: str, limits: Limits, expected: str) -> None:
    """Every wait ends, with a sentence, and everything is tidied up."""
    rehearsal.instead[gesture] = lambda address: None
    problem = rehearsal.play(limits=limits)
    assert problem is not None and expected in problem
    assert rehearsal.asked[-1] == gesture
    rehearsal.assert_hidden(problem)
    rehearsal.assert_tidy()


def test_refused_consents(rehearsal: Rehearsal) -> None:
    """Drive unticked, then another account than the one signed in: told, tried twice, stopped."""
    tries = iter(
        [
            lambda a: rehearsal.consent(a, A, granted_scopes=["openid", USERINFO_EMAIL]),
            lambda a: rehearsal.consent(a, INTRUDER),
        ]
    )
    rehearsal.instead["connexion du Drive:A"] = lambda address: next(tries)(address)
    problem = rehearsal.play()
    assert "n'a pas été coché" in rehearsal.output
    assert problem is not None and "avec lequel tu viens de te connecter" in problem
    rehearsal.assert_hidden(problem)
    rehearsal.assert_tidy()


def test_another_account_signs_in(rehearsal: Rehearsal) -> None:
    rehearsal.instead["connexion à Forge:B"] = lambda a: rehearsal.consent(a, INTRUDER)
    problem = rehearsal.play()
    assert problem is not None and "LIVE_DRIVE_ACCOUNT_B" in problem
    rehearsal.assert_hidden(problem)
    rehearsal.assert_tidy()


@pytest.mark.parametrize(
    ("prepare", "expected"),
    [
        (lambda r: r.drive.trash(r.contract.id), "exactement un fichier de chaque type"),
        (lambda r: r.drive.share(r.folder.id, user=B.email), "Trouvés : 4"),
        (lambda r: r.drive.share(r.contract.id, anyone=True), "Accès limité"),
        (lambda r: r.drive.unshare(r.tariffs.id, B.email), "Trouvés : 0"),
    ],
    ids=["missing-file", "whole-folder", "link", "not-shared"],
)
def test_a_badly_prepared_folder_is_told_before_any_reading(
    rehearsal: Rehearsal, prepare: Callable[[Rehearsal], object], expected: str
) -> None:
    prepare(rehearsal)
    problem = rehearsal.play()
    assert problem is not None and expected in " ".join(problem.replace("« ", "").split())
    assert rehearsal.reader.calls == []
    rehearsal.assert_tidy()


def test_an_unexpected_error_shows_no_value(
    rehearsal: Rehearsal, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An exception that carries a token, an address and Google's code: its class and its stack
    only; what it logged is masked, which is an incident of its own."""

    def broken(address: str) -> None:
        token = rehearsal.google.issued_refresh_tokens[0]
        logging.getLogger("forge.wombat").error("failed for %s", A.email)
        raise RuntimeError(f"{token} {A.email} {rehearsal.google.issued_codes[-1]}")

    rehearsal.instead["modifier"] = broken
    problem = rehearsal.play()
    assert problem is not None
    assert "Erreur inattendue : RuntimeError (" in problem and "edit_and_rename" in problem
    assert "INCIDENT : un secret ou une adresse dans un journal (forge.wombat)." in problem
    rehearsal.assert_hidden(problem, caplog.text)
    rehearsal.assert_tidy()


def test_ctrl_c_tidies_up(rehearsal: Rehearsal) -> None:
    def interrupted(address: str) -> None:
        raise KeyboardInterrupt

    rehearsal.instead["modifier"] = interrupted
    with pytest.raises(KeyboardInterrupt):
        rehearsal.play()
    rehearsal.assert_tidy()


def test_a_revocation_that_fails_is_told(rehearsal: Rehearsal) -> None:
    """Google does not answer the revocation: the rest is tidied up, and the person is told to
    withdraw the access by hand."""
    rehearsal.google.revoke_failure = "server_error"
    problem = rehearsal.play()
    assert problem is not None
    assert "Google n'a pas accepté la révocation" in problem
    for who in "AB":
        assert f"autorisation du compte {who} non révoquée : retire l'application" in problem
    assert "U3  INFIRMÉ :" in rehearsal.output
    rehearsal.assert_hidden(problem)
    rehearsal.google.revoke_failure = None
    assert {t: n for t, n in live_row_counts().items() if n and t != "alembic_version"} == {}


# --- the pure parts ---


def test_missing_values_are_named_never_shown() -> None:
    nothing = LiveDrive(_env_file=None)  # type: ignore[call-arg]
    developer = Settings(_env_file=None, google_client_id="zorglub-client")  # type: ignore[call-arg]
    reason = why_not(nothing, developer)
    assert reason is not None and "zorglub" not in reason
    for name in ("GOOGLE_CLIENT_SECRET", "LIVE_DRIVE_ACCOUNT_A", "LIVE_DRIVE_FOLDER_ID"):
        assert name in reason
    assert "GOOGLE_CLIENT_ID" not in reason

    developer = developer.model_copy(update={"google_client_secret": SecretStr("wombat-secret")})
    address = "https://drive.google.com/drive/folders/1quetzal"
    live = LiveDrive(
        _env_file=None,  # type: ignore[call-arg]
        live_drive_account_a=A.email,  # type: ignore[arg-type]
        live_drive_account_b=B.email,  # type: ignore[arg-type]
        live_drive_folder_id=address,  # type: ignore[arg-type]
    )
    reason = why_not(live, developer)
    assert reason is not None and "l'identifiant seul" in reason and "quetzal" not in reason
    assert A.email not in repr(live) and "quetzal" not in repr(live)
    ready = live.model_copy(update={"live_drive_folder_id": SecretStr("1quetzal-wombat")})
    assert why_not(ready, developer) is None


@pytest.mark.parametrize(
    ("other", "same"),
    [
        ("Essai.Quetzal.A@gmail.com", True),
        ("essaiquetzala+forge@googlemail.com", True),
        ("essai.quetzal.b@gmail.com", False),
        ("essai.quetzal.a@example.com", False),
    ],
)
def test_same_google_account(other: str, same: bool) -> None:
    assert same_google_account(A.email, other) is same


def test_logs_and_console_are_masked(caplog: pytest.LogCaptureFixture) -> None:
    secrets = Secrets()
    secrets.add("Jeton-Zorglub")
    caplog.set_level(logging.DEBUG)
    logger = logging.getLogger("forge.essai")
    with MaskedLogs(secrets).installed() as logs:
        logger.warning("ordinary %s", "line")
        logger.warning("token %s", "jeton-zorglub")
        try:
            raise ValueError("JETON-ZORGLUB")
        except ValueError:
            logger.exception("failed")
        for name in ("httpx", "httpx2"):  # the second one is the browser's side (`TestClient`)
            logging.getLogger(name).info("GET https://example.com/?code=x")
    assert "example.com" not in caplog.text
    assert "zorglub" not in caplog.text.casefold() and "ordinary line" in caplog.text
    said: list[str] = []
    Console(secrets, said.append).say("ligne ordinaire\nle JETON-zorglub")
    assert said == ["ligne ordinaire", MASKED]
    assert logs.leaks == {"forge.essai"} and "zorglub" not in repr(secrets)


async def test_observed_transport_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Over a real connection (the loopback): the client reads the whole answer, streamed or not,
    and the tokens are kept, hidden."""
    body = {"access_token": "jeton-acces", "refresh_token": "jeton-long", "scope": DRIVE_READONLY}
    monkeypatch.setattr(drive_observer, "operation_of", lambda request: "oauth.token")
    seen, secrets = Seen(), Secrets()
    with FakeProviderServer(200, body) as server:
        transport = ObservedGoogle(httpx.AsyncHTTPTransport(), seen, secrets)
        async with httpx.AsyncClient(transport=transport) as client:
            form = {"grant_type": "authorization_code", "code": "code-quetzal"}
            answer = await client.post(f"{server.base_url}/token", data=form)
            assert answer.json() == body
            async with client.stream("POST", f"{server.base_url}/token", data=form) as streamed:
                assert b"".join([part async for part in streamed.aiter_bytes()]) == answer.content
        assert server.requests[0].body == b"grant_type=authorization_code&code=code-quetzal"
    assert seen.refresh_tokens == ["jeton-long"] * 2 and seen.offline
    assert secrets.held_by("x CODE-quetzal x") and "jeton" not in repr(seen)


def test_facts_are_a_closed_list() -> None:
    facts = Facts()
    facts.note("R3", "infirmé", "relue")
    assert facts.refuted() == ["R3"] and facts.verdict("U1") == "non observé"
    assert len(facts.lines()) == 12
    with pytest.raises(KeyError):
        facts.note("U11", "confirmé", "")
