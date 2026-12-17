"""The Drive connector with the REAL Google (spec 006, T072; AC-74, FR-69; plan P17).

Skipped unless RUN_LIVE=1 and RUN_MODELS=1, and without the `LIVE_DRIVE_*` values of `.env`. Run
only with the user's agreement for this very run, and with the user in front of a browser:

    $env:RUN_LIVE=1; $env:RUN_MODELS=1; uv run pytest -m live -s tests/live/test_drive_live.py

It is guided (`-s`): it prints what to do in the browser and watches Google until it is done;
nothing is typed in the terminal. The steps, what is checked and what is hidden are in
`drive_scenario.py`, rehearsed in `check.ps1` with the fake Google and the fake Drive
(`tests/test_drive_live_scenario.py`). Two Gmail test accounts, fictitious files, `forge_test`,
Drive read-only, no conversation model; everything is revoked and deleted at the end.

What the user prepares: README, « Test avec le vrai Google ».
"""

import time
from functools import partial
from pathlib import Path

import httpx
import pytest
from alembic.config import Config as AlembicConfig
from cryptography.fernet import Fernet
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.clock import SystemClock
from app.core.config import Settings
from app.drive.client import is_drive_id
from app.ingestion.embedder import TokenCounter, model_dir
from app.ingestion.embedding_service import EmbeddingClient
from app.ingestion.reader_process import ReaderFactory
from app.ingestion.worker import DOCLING_READER
from app.services.storage import OriginalStore
from tests.conftest import REPO_ROOT, database_url_from_env, settings_for_tests
from tests.evaluations.chain import campaign_worker
from tests.evaluations.execution import CampaignRefused, require_memory, require_ollama_idle
from tests.live.drive_observer import Console, Secrets
from tests.live.drive_scenario import Stage, play, redirections
from tests.models.test_local_models import embedding_service, load_bge_m3, models_settings

COMMAND = "uv run pytest -m live -s tests/live/test_drive_live.py"


class LiveDrive(BaseSettings):
    """The `LIVE_DRIVE_*` values (environment, then the repo-root `.env`), never shown."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    live_drive_account_a: SecretStr = SecretStr("")
    live_drive_account_b: SecretStr = SecretStr("")
    live_drive_folder_id: SecretStr = SecretStr("")
    live_drive_relay_port: int = Field(default=8765, ge=1024, le=65_535)


def why_not(live: LiveDrive, developer: Settings) -> str | None:
    """Why the test cannot start, in French, by the names of the variables only; or None."""
    values = {
        "GOOGLE_CLIENT_ID": developer.google_client_id,
        "GOOGLE_CLIENT_SECRET": developer.google_client_secret
        and developer.google_client_secret.get_secret_value(),
        "LIVE_DRIVE_ACCOUNT_A": live.live_drive_account_a.get_secret_value(),
        "LIVE_DRIVE_ACCOUNT_B": live.live_drive_account_b.get_secret_value(),
        "LIVE_DRIVE_FOLDER_ID": live.live_drive_folder_id.get_secret_value(),
    }
    missing = [name for name, value in values.items() if not value]
    if missing:
        return (
            f"Test réel de Drive non lancé : il manque {', '.join(missing)} dans le .env de la "
            "racine (voir le README, « Test avec le vrai Google »)."
        )
    if not is_drive_id(values["LIVE_DRIVE_FOLDER_ID"]):
        return (
            "Test réel de Drive non lancé : LIVE_DRIVE_FOLDER_ID doit être l'identifiant seul du "
            "dossier, c'est-à-dire la fin de son adresse dans Drive, sans le reste."
        )
    return None


@pytest.mark.live
@pytest.mark.models
def test_drive_end_to_end_with_real_google(
    request: pytest.FixtureRequest, migrated_db: AlembicConfig, tmp_path: Path
) -> None:
    """AC-74 (FR-2, FR-69): two accounts connect their Drive (identity and read-only), the folder
    is mounted and indexed, native files exported; only the modified file is read again; the
    account with access gets passages of the file, the other does not; once its share is removed
    in Drive, the file is excluded within 5 minutes; disconnecting revokes the authorization."""
    if request.config.getoption("capture") != "no":
        pytest.skip(f"Test guidé : lance-le avec -s, pour voir ses consignes ({COMMAND}).")
    live, developer = LiveDrive(), Settings()
    reason = why_not(live, developer)
    if reason is not None:
        pytest.skip(reason)
    local = models_settings()
    refused = None
    try:
        require_ollama_idle(developer.ollama_base_url)
        require_memory("real_reading")
    except CampaignRefused as error:
        refused = str(error)
    if refused is not None:
        pytest.fail(refused, pytrace=False)

    secrets = Secrets()
    console = Console(secrets)
    console.say("\nTest réel du connecteur Drive. Chargement du modèle d'embeddings…")
    with embedding_service(load_bge_m3(local)) as service:
        assert developer.google_client_secret is not None
        drive_key = Fernet.generate_key().decode()  # of this run only, never the one of `.env`
        client_secret = developer.google_client_secret.get_secret_value()
        secrets.add(drive_key, client_secret, service["embedding_service_key"])
        settings = settings_for_tests(
            **service,
            **redirections(live.live_drive_relay_port),
            google_client_id=developer.google_client_id,
            google_client_secret=client_secret,
            oidc_clock_skew_seconds=developer.oidc_clock_skew_seconds,
            drive_token_encryption_key=drive_key,
            database_worker_url=database_url_from_env("TEST_DATABASE_WORKER_URL"),
            # Google may tell a change late: the test asks again, without the 15 minutes of FR-26.
            drive_manual_sync_min_interval_seconds=1,
            read_timeout_seconds=600,
        )
        store = OriginalStore(tmp_path / "originals", tmp_path / "staging")
        artifacts = str(Path(settings.local_models_dir) / "docling")
        worker = partial(
            campaign_worker,
            1,  # its guard: `forge_test` only
            settings,
            store=store,
            reader=ReaderFactory(DOCLING_READER, {"artifacts_path": artifacts}),
            embedder=EmbeddingClient(settings, TokenCounter(model_dir(settings))),
            clock=SystemClock(),
        )
        problem = play(
            Stage(
                account_a=live.live_drive_account_a.get_secret_value(),
                account_b=live.live_drive_account_b.get_secret_value(),
                folder_id=live.live_drive_folder_id.get_secret_value(),
                port=live.live_drive_relay_port,
                settings=settings,
                store=store,
                clock=SystemClock(),
                pause=time.sleep,
                transport=httpx.AsyncHTTPTransport,
                probe_transport=httpx.HTTPTransport,
                embedder=EmbeddingClient(settings),
                worker=lambda transport: worker(drive_transport=transport),
                secrets=secrets,
                console=console,
            )
        )
    if problem is not None:
        pytest.fail(problem, pytrace=False)  # the sentence only: no argument, no local value
