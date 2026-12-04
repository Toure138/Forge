"""Starting the ingestion worker (spec 004, T036; AC-35 (models missing), FR-30, P2, P7).

`python -m app.ingestion.worker` checks the local models before anything else: missing, it says
which command installs them and how much room they take, and exits with code 1; the API does not
depend on it and answers. The worker runs on a selector loop (psycopg async under Windows), behind
an `if __name__ == "__main__"` guard (`spawn` re-imports the main module in the reading child),
and loads no model at startup (the reading child starts with the first document).
"""

import ast
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app.core.aio import selector_loop_factory
from app.ingestion import worker as worker_module
from tests.conftest import BACKEND_DIR, settings_for_tests
from tests.factories import World
from tests.fakes import files
from tests.ingestion.test_local_models_command import loaded_model_libraries, write_t001_layout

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
    seen: dict[str, Any] = {}

    def run(coroutine: Any, *, loop_factory: Any = None) -> int:
        seen["loop_factory"] = loop_factory
        coroutine.close()
        return 0

    monkeypatch.setattr(worker_module.asyncio, "run", run)
    assert worker_module.main(settings_for_tests(local_models_dir=root)) == 0
    assert seen["loop_factory"] is selector_loop_factory

    assert loaded_model_libraries("app.ingestion.worker") == "[]"
