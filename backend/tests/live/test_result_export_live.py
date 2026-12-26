"""Sending a result to the REAL Google Docs and Sheets (spec 022, T022; AC-16, Q9).

Never run without a message of the user, given just before, for this very run: it signs a Google
TEST account in to Forge, asks it for the authorization to send (`drive.file`), and creates two
files in its Drive. Two variables, so that `pytest -m live` alone never starts it:

    $env:RUN_LIVE=1; $env:RUN_EXPORT_TRIAL=1
    uv run pytest -m live -s tests/live/test_result_export_live.py

It is guided (`-s`): it prints what to do in the browser, through the local relay of the Drive
test (`google_consent_relay.py`), and nothing is typed in the terminal. What it needs in the `.env`
of the repo root: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `LIVE_DRIVE_ACCOUNT_A` (the test
account, declared as a test user of the Google project) and `LIVE_DRIVE_RELAY_PORT` (its redirect
URI `http://localhost:<port>/callback` declared at Google); otherwise it is skipped. No model is
called; nothing is paid. The database is `forge_test`, emptied first; the encryption key is drawn
for this run only. At the end the authorization to send is withdrawn (revoked at Google); the two
files stay in the test account's Drive (FR-20), to be checked, then deleted by the user.

What is checked: Forge asks for the identity and `drive.file` only; each sending answers 201 with
a link to `docs.google.com`; the person opens each link and sees the expected content (AC-16: the
headings, the list and the table in the Doc, one tab with its header and numbers in the Sheet).
"""

import os
from typing import Any, Final
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.clock import SystemClock
from app.core.config import Settings
from app.core.seal import SealKey
from app.drive.export import checked_link
from app.main import create_app
from tests.api.result_exports import final, finished_run, sending
from tests.conftest import REPO_ROOT, TEST_BASE_URL, client_for, settings_for_tests
from tests.factories import CSRF_HEADER, ORG_HEADER, Person, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.google import DRIVE_FILE, expand_scopes
from tests.fakes.models import fake_models
from tests.live.drive_scenario import GOOGLE_CONSENT, redirections, same_google_account
from tests.live.google_consent_relay import ConsentRelay

VARIABLE: Final = "RUN_EXPORT_TRIAL"
COMMAND: Final = "uv run pytest -m live -s tests/live/test_result_export_live.py"
CONSENT_SECONDS: Final = 300.0
OPEN_SECONDS: Final = 300.0
EXPORT_SCOPES: Final = frozenset(expand_scopes(("openid", "email", DRIVE_FILE)))
TEXT: Final = (
    "# Essai d'envoi de Forge\n\n"
    "## Ce qui est vérifié\n\n"
    "- un titre, une liste et un **gras** ;\n"
    "- un lien écrit en texte : [Forge](https://example.com) ;\n"
    "- du `code` en chasse fixe.\n\n"
    "| Pays | Ventes |\n|---|---|\n| France | 1 200 |\n| Italie | 800 |\n| Formule | =1+1 |"
)

pytestmark = [
    pytest.mark.live,
    # Before any fixture: neither the settings nor the database are read.
    pytest.mark.skipif(
        os.getenv(VARIABLE) != "1",
        reason=f"real trial of the sending to Google: needs {VARIABLE}=1, and the user's agreement",
    ),
]


class LiveExport(BaseSettings):
    """The values of the Drive live test that this one uses (environment, then the repo-root
    `.env`), never shown."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    live_drive_account_a: SecretStr = SecretStr("")
    live_drive_relay_port: int = Field(default=8765, ge=1024, le=65_535)


def why_not(live: LiveExport, developer: Settings) -> str | None:
    """Why the trial cannot start, in French, by the names of the variables only; or None."""
    values = {
        "GOOGLE_CLIENT_ID": developer.google_client_id,
        "GOOGLE_CLIENT_SECRET": developer.google_client_secret
        and developer.google_client_secret.get_secret_value(),
        "LIVE_DRIVE_ACCOUNT_A": live.live_drive_account_a.get_secret_value(),
    }
    missing = [name for name, value in values.items() if not value]
    if missing:
        return (
            f"Essai réel de l'envoi non lancé : il manque {', '.join(missing)} dans le .env de la "
            "racine (voir docs/commandes.md, « Essai réel de l'envoi vers Google »)."
        )
    return None


def _query_of(location: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}


def through_google(location: str, port: int, what: str) -> dict[str, str]:
    """The person at Google's page `location`, through the local relay; Google's answer."""
    if not location.startswith(GOOGLE_CONSENT):
        pytest.fail(f"{what} : l'adresse de Google n'a pas pu être obtenue.", pytrace=False)
    with ConsentRelay(location, _query_of(location).get("state", ""), port=port) as relay:
        print(
            f"  Dans la fenêtre où le compte de test est connecté, ouvre {relay.address}\n"
            f"  puis suis Google ({what}). Délai : {round(CONSENT_SECONDS / 60)} min."
        )
        return relay.wait(CONSENT_SECONDS).params


def sign_in(client: TestClient, port: int, expected: str) -> Person:
    """Forge's own sign-in (identity only): the authorization to send must come from this very
    account (FR-18)."""
    sent = client.get("/api/auth/login", follow_redirects=False)
    answer = through_google(sent.headers.get("location", ""), port, "connexion à Forge")
    back = client.get("/api/auth/callback", params=answer, follow_redirects=False)
    if "login_error" in back.headers.get("location", "login_error"):
        pytest.fail("Le compte de test n'a pas pu se connecter à Forge.", pytrace=False)
    session = client.get("/api/auth/session").json()
    if not same_google_account(session["user"]["email"], expected):
        pytest.fail("Le compte choisi n'est pas celui de LIVE_DRIVE_ACCOUNT_A.", pytrace=False)
    client.headers[CSRF_HEADER] = session["csrf_token"]
    return Person("essai", UUID(session["user"]["id"]), "", "", "", "")


def authorize_export(client: TestClient, port: int) -> None:
    """AC-11 with the real Google: the identity and `drive.file`, nothing more."""
    asked = client.post("/api/drive/export-authorizations")
    assert asked.status_code == 204, asked.text
    sent = client.get("/api/drive/export-authorize", follow_redirects=False)
    location = sent.headers.get("location", "")
    scopes = set(expand_scopes(_query_of(location).get("scope", "").split()))
    assert scopes == EXPORT_SCOPES, "Forge must ask for the identity and drive.file only"
    answer = through_google(location, port, "autorisation d'envoi")
    back = client.get("/api/drive/callback", params=answer, follow_redirects=False)
    result = back.headers.get("location", "").removeprefix(f"{TEST_BASE_URL}/?drive_export=")
    if result != "connected":
        pytest.fail(f"Autorisation d'envoi non donnée ({result}).", pytrace=False)


def show(url: str, port: int, what: str) -> bool:
    """The person opens the created file through the relay (its address is never printed)."""
    with ConsentRelay(url, "", port=port) as relay:
        print(f"  Ouvre {relay.address} : {what}. Sans action, le test continue dans 5 min.")
        return relay.opened(OPEN_SECONDS)


def test_send_once_to_docs_and_once_to_sheets(request: pytest.FixtureRequest, world: World) -> None:
    """AC-16: a fictitious result sent once to Docs and once to Sheets; both files are created and
    open in Google with the expected content (seen by the person)."""
    if request.config.getoption("capture") != "no":
        pytest.skip(f"Essai guidé : lance-le avec -s, pour voir ses consignes ({COMMAND}).")
    live, developer = LiveExport(), Settings()
    reason = why_not(live, developer)
    if reason is not None:
        pytest.skip(reason)
    assert developer.google_client_secret is not None
    port = live.live_drive_relay_port
    settings = settings_for_tests(
        **redirections(port),
        google_client_id=developer.google_client_id,
        google_client_secret=developer.google_client_secret.get_secret_value(),
        oidc_clock_skew_seconds=developer.oidc_clock_skew_seconds,
        drive_token_encryption_key=Fernet.generate_key().decode(),  # of this run only
    )
    key = SealKey.from_settings(settings)
    assert key is not None
    app = create_app(
        fake_models(),  # no conversation model is ever called
        settings=settings,
        catalog=TEST_CATALOG,
        http_transport=None,  # the real Google
        clock=SystemClock(),
        store=world.store,
        embedder=world.embedder,
    )
    print("\nEssai réel de l'envoi vers Google Docs et Sheets.")
    with client_for(app) as client:
        person = sign_in(client, port, live.live_drive_account_a.get_secret_value())
        world.add_member(world.acme, person, "member")
        client.headers[ORG_HEADER] = str(world.acme)
        kb = world.kb("Essai d'envoi", world.acme, "standard", members={person: "owner"})
        run = finished_run(world, person, [kb])
        authorize_export(client, port)
        opened: dict[str, bool] = {}
        try:
            expected = {
                "document": "le Doc doit montrer les titres, la liste, le lien en texte et le "
                "tableau",
                "spreadsheet": "le Sheet doit avoir un onglet « Tableau 1 », son en-tête, des "
                "nombres alignés à droite et « =1+1 » en texte",
            }
            for kind, what in expected.items():
                body: dict[str, Any] = sending(
                    final(run, TEXT, key=key), kind, title=f"Essai Forge 022 ({kind})"
                )
                response = client.post(f"/api/workflow-runs/{run.id}/exports", json=body)
                assert response.status_code == 201, response.json().get("code")
                url = response.json()["url"]
                assert checked_link(url) == url
                opened[kind] = show(url, port, what)
        finally:
            withdrawn = client.delete("/api/drive/export-connection")
            print(f"  Autorisation d'envoi retirée (réponse {withdrawn.status_code}).")
    print(
        "  Les deux fichiers restent dans le Drive du compte de test : vérifie-les, puis "
        "supprime-les."
    )
    assert opened == {"document": True, "spreadsheet": True}, "a file was not opened in time"
