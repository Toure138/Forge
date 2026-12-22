"""Repository hygiene: local data (originals, staging, local models) never reaches git (AC-88);
the details of an evaluation campaign stay on the workstation, only their summaries may be
tracked (spec 005, FR-46, AC-44)."""

import shutil
import subprocess
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[2]

DATA_PATHS = ("data/models/x", "data/originals/x", "data/staging/x")

# Spec 005: the detail of a campaign and the cache of the real chain, under `data/evaluations/`.
CAMPAIGN_DETAIL_PATHS = ("data/evaluations/x/detail.json", "data/evaluations/cache/x")
CAMPAIGN_DETAIL_NAMES = frozenset({"detail.json", "detail.md"})


def _git() -> str:
    git = shutil.which("git")
    assert git is not None, "git is required to check .gitignore"
    return git


def not_ignored(paths: Iterable[str], repo_root: Path = REPO_ROOT) -> list[str]:
    """The paths of `paths` that git would track, whether or not they exist (`--no-index`)."""
    wanted = list(paths)
    result = subprocess.run(
        [_git(), "check-ignore", "--no-index", *wanted],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    ignored = set(result.stdout.split())
    return [path for path in wanted if path not in ignored]


def tracked_files(repo_root: Path = REPO_ROOT) -> list[str]:
    result = subprocess.run(
        [_git(), "ls-files", "-z"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    return [path for path in result.stdout.split("\0") if path]


def forbidden_tracked(paths: Iterable[str]) -> list[str]:
    """Tracked paths that must stay local: a campaign detail anywhere, anything under `data/`."""
    return [
        path
        for path in paths
        if PurePosixPath(path).name in CAMPAIGN_DETAIL_NAMES
        or PurePosixPath(path).parts[:1] == ("data",)
    ]


def test_data_dir_is_git_ignored() -> None:
    missing = not_ignored(DATA_PATHS)
    assert not missing, f"not ignored by git: {missing} (add `/data/` to the root .gitignore)"


def test_campaign_details_are_never_tracked() -> None:
    """AC-44 (repository part): the detail of a campaign and the cache are ignored, and no
    detail nor anything under `data/` is tracked; a summary (`summary.{json,md}`) may be."""
    missing = not_ignored(CAMPAIGN_DETAIL_PATHS)
    assert not missing, f"not ignored by git: {missing} (add `/data/` to the root .gitignore)"
    tracked = forbidden_tracked(tracked_files())
    assert not tracked, (
        f"campaign details or local data tracked by git: {tracked} "
        "(`git rm --cached` them: details stay in data/evaluations/, FR-46)"
    )
