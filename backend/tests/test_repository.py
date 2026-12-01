"""Repository hygiene: local data (originals, staging, local models) never reaches git (AC-88)."""

import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

DATA_PATHS = ("data/models/x", "data/originals/x", "data/staging/x")


def test_data_dir_is_git_ignored() -> None:
    git = shutil.which("git")
    assert git is not None, "git is required to check .gitignore"
    result = subprocess.run(
        [git, "check-ignore", "--no-index", *DATA_PATHS],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    ignored = set(result.stdout.split())
    missing = [path for path in DATA_PATHS if path not in ignored]
    assert not missing, f"not ignored by git: {missing} (add `/data/` to the root .gitignore)"
