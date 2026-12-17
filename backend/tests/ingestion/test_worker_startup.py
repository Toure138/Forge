"""Starting the ingestion worker (spec 004, T036, T038b; AC-35 (models missing), FR-30, P2, P7,
P20).

`python -m app.ingestion.worker` checks the local models before anything else: missing, it says
which command installs them and how much room they take, and exits with code 1; the API does not
depend on it and answers. The worker runs on a selector loop (psycopg async under Windows), behind
an `if __name__ == "__main__"` guard (`spawn` re-imports the main module in the reading child),
and loads no model at startup (the reading child starts with the first document). Its embedder is
the client of the embedding service, with bge-m3's local tokenizer to count tokens (T038b).
"""

import ast
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.aio import selector_loop_factory
from app.ingestion import worker as worker_module
from app.ingestion.embedder import model_dir
from tests.conftest import BACKEND_DIR, settings_for_tests
from tests.factories import World
from tests.fakes import files
from tests.ingestion.test_local_models_command import loaded_model_libraries, write_t001_layout
from tests.ingestion.test_token_counter import _write_tokenizer

DOWNLOAD_COMMAND = "uv run python -m app.ingestion.local_models download"


def test_worker_refuses_to_start_without_models(tmp_path: Path) -> None:
    """AC-35 (FR-30): with no local models, `python -m app.ingestion.worker` exits with code 1
    and an explicit message: the command that installs them and the room they take."""
    environment = {**os.environ, "LOCAL_MODELS_DIR": str(tmp_path / "absent")}

    result = subprocess.run(
        [sys.executable, "-m", "app.ingestion.worker"],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=BACKEND_DIR,
        env=environment,
    )

    assert result.returncode == 1, result.stderr
    assert DOWNLOAD_COMMAND in result.stderr
    assert " Go" in result.stderr
    assert "Traceback" not in result.stderr


def test_api_answers_while_models_missing(
    kb_world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """AC-35 (FR-30): the models missing, the worker refuses to start, and the API still answers:
    health, and an upload, accepted and left `pending`."""
    world = kb_world
    absent = {"local_models_dir": tmp_path / "absent"}

    assert worker_module.main(settings_for_tests(**absent)) == 1
    assert DOWNLOAD_COMMAND in capsys.readouterr().err

    carole = world.client_as(world.carole, world.acme, settings=absent)
    assert carole.get("/api/health").status_code == 200
    response = carole.post(
        f"/api/knowledge-bases/{world.contrats.id}/documents",
        content=files.pdf(91),
        headers={"Content-Type": "application/octet-stream", "X-File-Name": "Contrat.pdf"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "pending"


def test_worker_main_uses_selector_loop_and_main_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan « Processus »: the module runs `main()` only under `if __name__ == "__main__"`, and
    `main` runs the worker on the selector loop; importing the worker loads no model library."""
    tree = ast.parse(Path(worker_module.__file__).read_text(encoding="utf-8"))
    guards = [
        node
        for node in tree.body
        if isinstance(node, ast.If)
        and ast.unparse(node.test) in {"__name__ == '__main__'", '__name__ == "__main__"'}
    ]
    assert len(guards) == 1
    assert "main()" in ast.unparse(guards[0])
    calls_at_top = [
        node
        for node in tree.body
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
    ]
    assert calls_at_top == []  # nothing runs on import

    root = tmp_path / "models"
    write_t001_layout(root)
    _write_tokenizer(model_dir(settings_for_tests(local_models_dir=root)))
    seen: dict[str, Any] = {}

    def run(coroutine: Any, *, loop_factory: Any = None) -> int:
        seen["loop_factory"] = loop_factory
        coroutine.close()
        return 0

    monkeypatch.setattr(worker_module.asyncio, "run", run)
    assert worker_module.main(settings_for_tests(local_models_dir=root)) == 0
    assert seen["loop_factory"] is selector_loop_factory

    assert loaded_model_libraries("app.ingestion.worker") == "[]"


WORKER_PROBE = """
import asyncio, json, sys
from pathlib import Path
from app.core.config import Settings
from app.ingestion import worker

seen = {}

async def serve(settings, *, embedder, **options):
    seen["class"] = f"{type(embedder).__module__}.{type(embedder).__name__}"
    seen["model_id"] = embedder.model_id
    seen["dimension"] = embedder.dimension
    seen["tokens"] = embedder.count_tokens("le préavis est de trois mois .")
    return 0

worker.serve = serve
code = worker.main(Settings(_env_file=None, local_models_dir=Path(sys.argv[1])))
seen["code"] = code
seen["loaded"] = sorted(
    m for m in ("torch", "sentence_transformers", "transformers", "docling") if m in sys.modules
)
print(json.dumps(seen))
"""


def test_worker_main_uses_embedding_client_and_never_imports_torch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Plan P20 (amended after T001): `main` gives the worker the client of the embedding service,
    which counts tokens with bge-m3's local `tokenizer.json` (no service needed for that) and
    expects `EMBEDDING_MODEL@EMBEDDING_MODEL_REVISION`; the worker process never imports PyTorch
    nor sentence-transformers (checked in a fresh interpreter, without `.env`). An unreadable
    tokenizer stops the worker with code 1 and the command that installs the models."""
    root = tmp_path / "models"
    write_t001_layout(root)
    _write_tokenizer(model_dir(settings_for_tests(local_models_dir=root)))

    result = subprocess.run(
        [sys.executable, "-c", WORKER_PROBE, str(root)],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=tmp_path,  # no `.env` around
        env={**os.environ, "PYTHONPATH": str(BACKEND_DIR)},
    )
    assert result.returncode == 0, result.stderr[-4000:]
    seen = json.loads(result.stdout.strip().splitlines()[-1])
    assert seen == {
        "class": "app.ingestion.embedding_service.EmbeddingClient",
        "model_id": "BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181",
        "dimension": 1024,
        "tokens": 7,
        "code": 0,
        "loaded": [],
    }

    broken = tmp_path / "broken"
    write_t001_layout(broken)  # `tokenizer.json` is a 10-byte stand-in: unreadable
    assert worker_module.main(settings_for_tests(local_models_dir=broken)) == 1
    error = capsys.readouterr().err
    assert DOWNLOAD_COMMAND in error
    assert "Traceback" not in error


def test_worker_never_logs_the_address_of_a_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Spec 006 (plan « Journaux », FR-58): the worker logs at INFO, the level at which `httpx`
    writes the full address of each request, with the identifiers of Drive files: not its logs."""
    root = tmp_path / "models"
    write_t001_layout(root)
    _write_tokenizer(model_dir(settings_for_tests(local_models_dir=root)))
    for name in ("httpx", "httpcore"):
        monkeypatch.setattr(logging.getLogger(name), "level", logging.NOTSET)
        logging.getLogger(name).manager._clear_cache()  # type: ignore[attr-defined]
    monkeypatch.setattr(worker_module.asyncio, "run", lambda coroutine, **_: coroutine.close() or 0)
    caplog.set_level(logging.INFO)  # what `basicConfig` sets in the worker's own process

    assert worker_module.main(settings_for_tests(local_models_dir=root)) == 0
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))) as http:
        http.get("https://www.googleapis.com/drive/v3/files/IDENTIFIANT-ZORGLUB?q=parents")

    assert "ZORGLUB" not in caplog.text and "googleapis" not in caplog.text


def test_worker_warns_without_embedding_service_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Hardening 2 (after T038b): without `EMBEDDING_SERVICE_KEY`, the worker still starts and
    waits for the embedding service, as the plan says (« Robustesse »: nothing claimed, no attempt
    used), but says so at startup: a clear warning that names the variable. With the key, no
    warning, and its value never appears."""
    root = tmp_path / "models"
    write_t001_layout(root)
    _write_tokenizer(model_dir(settings_for_tests(local_models_dir=root)))
    served: list[str] = []

    def run(coroutine: Any, *, loop_factory: Any = None) -> int:
        served.append("serve")
        coroutine.close()
        return 0

    monkeypatch.setattr(worker_module.asyncio, "run", run)

    assert worker_module.main(settings_for_tests(local_models_dir=root)) == 0
    warning = capsys.readouterr().err
    assert "EMBEDDING_SERVICE_KEY" in warning
    assert served == ["serve"]  # it goes on and waits

    key = "worker-test-key-0123456789abcdef-7Q4Z"
    keyed = settings_for_tests(local_models_dir=root, embedding_service_key=key)
    assert worker_module.main(keyed) == 0
    output = capsys.readouterr()
    assert "EMBEDDING_SERVICE_KEY" not in output.err
    assert key not in output.err + output.out
    assert served == ["serve", "serve"]
