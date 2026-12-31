"""The parts of `tests/run_parts.py` (`check.ps1`): no test file is forgotten, none runs twice."""

from pathlib import Path

import pytest

from tests.run_parts import ALONE, SECURITY, TESTS, PartsError, alone, of_phase, parts, whole


def files_of(paths: list[str], tests: Path) -> list[Path]:
    found: list[Path] = []
    for name in paths:
        path = tests / name
        found += path.rglob("test_*.py") if path.is_dir() else [path]
    return found


def test_each_test_file_is_in_one_part() -> None:
    for chosen in (parts(), whole()):
        files = [file for paths in chosen.values() for file in files_of(paths, TESTS)]
        assert sorted(files) == sorted(TESTS.rglob("test_*.py"))


def test_the_whole_suite_shares_the_api_tests_between_its_parts() -> None:
    """The tests that need `forge_test` still run there and nowhere else."""
    chosen = whole()
    assert all([path for path in paths if path.startswith("api/")] for paths in chosen.values())
    assert set(parts()["forge_test"]) <= set(chosen["forge_test"])
    assert not {*parts()["forge_test"]} & {*chosen["api"], *chosen["rest"]}


def test_a_timed_test_runs_after_the_parts() -> None:
    """Left out of the parts, it runs in the end: with the whole suite, and when it is asked for."""
    for name in ALONE:
        file, _, test = name.partition("::")
        assert f"def {test}(" in (TESTS / file).read_text(encoding="utf-8")
    phase = of_phase(["calculation", *{name.partition("::")[0] for name in ALONE[1:]}])
    assert alone(whole()) == list(ALONE) == alone(phase)
    always = [name for name in ALONE if name.partition("::")[0] in SECURITY]
    assert alone(of_phase([])) == always != list(ALONE)


def test_a_new_file_or_directory_goes_to_the_rest(tmp_path: Path) -> None:
    for name in ("api/test_a.py", "db/test_b.py", "new/deep/test_c.py", "test_d.py", "fakes/e.py"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    assert parts(tmp_path)["rest"] == ["new", "test_d.py"]


def test_a_phase_runs_the_security_tests_and_those_named() -> None:
    """Each file once; the tests that need `forge_test` run there and nowhere else."""
    alone, more = of_phase([]), of_phase(["services", "api/test_analyst_rights.py", "test_api.py"])
    security = files_of(list(SECURITY), TESTS)
    assert sorted(TESTS / file for paths in alone.values() for file in paths) == sorted(security)
    ran = [TESTS / file for paths in more.values() for file in paths]
    assert sorted(ran) == sorted({*security, *files_of(["services", "test_api.py"], TESTS)})
    assert {file.split("/")[0] for file in more["forge_test"]} == {"db", "api"}
    assert not [file for part in ("api", "rest") for file in more[part] if file.startswith("db/")]


def test_a_phase_refuses_a_name_without_test() -> None:
    with pytest.raises(PartsError, match="test_forgotten"):
        of_phase(["api/test_forgotten.py"])
