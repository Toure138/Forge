"""The local models command (spec 004, T036; FR-30, FR-75, P7, plan « Scripts » amended after T001).

`python -m app.ingestion.local_models download` fetches bge-m3 at its pinned revision without the
ONNX copy, and Docling's restricted artifacts (Heron at its pinned revision, TableFormer, RapidOCR
`torch`), into `LOCAL_MODELS_DIR` with the layout measured in T001; `check` tells what is present
and how much room it takes. The downloaders are fakes here: no network, nothing written outside
`tmp_path`. The worker's startup check (`present`) is the same test of the layout.
"""

import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from app.ingestion import local_models
from tests.conftest import BACKEND_DIR, settings_for_tests

BGE_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
HERON_REVISION = "8f39ad3c0b4c58e9c2d2c84a38465abf757272d8"

# The layout of `data/models/` after T001 (Journal, 2026-12-01), files that the readers need.
BGE_FILES = [
    f"bge-m3/{BGE_REVISION}/{name}"
    for name in (
        "config.json",
        "config_sentence_transformers.json",
        "modules.json",
        "pytorch_model.bin",
        "sentence_bert_config.json",
        "sentencepiece.bpe.model",
        "special_tokens_map.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "1_Pooling/config.json",
        f".cache/huggingface/trees/{BGE_REVISION}.json",
    )
]
HERON_FILES = [
    f"docling/docling-project--docling-layout-heron/{name}"
    for name in (
        "config.json",
        "model.safetensors",
        "preprocessor_config.json",
        f".cache/huggingface/trees/{HERON_REVISION}.json",
    )
]
TABLEFORMER_FILES = [
    f"docling/docling-project--docling-models/model_artifacts/tableformer/{name}"
    for name in (
        "accurate/tableformer_accurate.safetensors",
        "accurate/tm_config.json",
        "fast/tableformer_fast.safetensors",
        "fast/tm_config.json",
    )
]
RAPIDOCR_FILES = [
    f"docling/RapidOcr/{name}"
    for name in (
        "PP-OCRv6_det_small.pth",
        "PP-OCRv6_rec_small.pth",
        "ch_ppocr_mobile_v2.0_cls_mobile.pth",
        "ppocrv6_dict.txt",
    )
]
T001_LAYOUT = BGE_FILES + HERON_FILES + TABLEFORMER_FILES + RAPIDOCR_FILES


def write_files(root: Path, names: Iterable[str], size: int = 10) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)


def write_t001_layout(root: Path, *, skip: Iterable[str] = ()) -> None:
    """Small stand-ins for the T001 files (10 bytes each), but those in `skip`."""
    skipped = set(skip)
    write_files(root, [name for name in T001_LAYOUT if name not in skipped])


class FakeDownloaders:
    """Records each call and writes what the real downloader would have written (in `root`)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def snapshot_download(self, **kwargs: Any) -> str:
        self.calls.append(("snapshot_download", kwargs))
        write_files(self.root, BGE_FILES)
        return str(kwargs["local_dir"])

    def docling_models(self, **kwargs: Any) -> None:
        self.calls.append(("download_models", kwargs))
        if kwargs.get("with_tableformer"):
            write_files(self.root, TABLEFORMER_FILES)
        if kwargs.get("with_rapidocr"):
            write_files(self.root, RAPIDOCR_FILES)

    def heron(self, **kwargs: Any) -> Path:
        self.calls.append(("download_hf_model", kwargs))
        write_files(self.root, HERON_FILES)
        return Path(kwargs["local_dir"])

    def fetchers(self) -> local_models.Downloaders:
        return local_models.Downloaders(
            snapshot_download=self.snapshot_download,
            docling_models=self.docling_models,
            heron=self.heron,
        )


def files_under(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def test_download_pins_revision_and_skips_onnx(tmp_path: Path) -> None:
    """Plan « Scripts » (amended after T001): bge-m3 by `snapshot_download` at the pinned revision,
    the plan's `allow_patterns` and `ignore_patterns=["onnx/*"]`, into `bge-m3/<revision>/`;
    Docling restricted (no layout model of its own, no code and formulas, no picture classifier,
    RapidOCR `torch` only) into `docling/`; Heron alone at its pinned revision. Nothing is written
    outside `LOCAL_MODELS_DIR`; a second run downloads nothing (no re-download without asking)."""
    root = tmp_path / "models"
    settings = settings_for_tests(local_models_dir=root)
    fakes = FakeDownloaders(root)
    printed: list[str] = []

    report = local_models.download(settings, downloaders=fakes.fetchers(), out=printed.append)

    assert report.complete
    assert local_models.present(settings)
    calls = dict(fakes.calls)
    assert list(calls) == ["snapshot_download", "download_models", "download_hf_model"]
    assert calls["snapshot_download"] == {
        "repo_id": "BAAI/bge-m3",
        "revision": BGE_REVISION,
        "local_dir": root / "bge-m3" / BGE_REVISION,
        "allow_patterns": [
            "*.json",
            "pytorch_model.bin",
            "sentencepiece.bpe.model",
            "1_Pooling/*",
            "modules.json",
        ],
        "ignore_patterns": ["onnx/*"],
    }
    assert calls["download_models"] == {
        "output_dir": root / "docling",
        "progress": True,
        "with_layout": False,
        "with_tableformer": True,
        "with_code_formula": False,
        "with_picture_classifier": False,
        "with_rapidocr": True,
        "rapidocr_models": ["torch:ch"],
    }
    assert calls["download_hf_model"] == {
        "repo_id": "docling-project/docling-layout-heron",
        "revision": HERON_REVISION,
        "local_dir": root / "docling" / "docling-project--docling-layout-heron",
        "progress": True,
    }
    assert files_under(tmp_path) == {f"models/{name}" for name in T001_LAYOUT}
    assert any("Go" in line for line in printed)

    fakes.calls.clear()
    again = local_models.download(settings, downloaders=fakes.fetchers(), out=printed.append)
    assert again.complete and fakes.calls == []


def test_download_fetches_only_what_is_missing(tmp_path: Path) -> None:
    """Only the missing component is fetched: RapidOCR missing → Docling's downloader without
    TableFormer; bge-m3 and Heron untouched."""
    root = tmp_path / "models"
    write_t001_layout(root, skip=RAPIDOCR_FILES)
    fakes = FakeDownloaders(root)

    report = local_models.download(
        settings_for_tests(local_models_dir=root), downloaders=fakes.fetchers(), out=lambda _: None
    )

    assert report.complete
    assert [(name, kwargs["with_tableformer"]) for name, kwargs in fakes.calls] == [
        ("download_models", False)
    ]


def run_check(root: Path) -> tuple[int, str]:
    printed: list[str] = []
    code = local_models.run(
        ["check"], settings=settings_for_tests(local_models_dir=root), out=printed.append
    )
    return code, "\n".join(printed)


def test_check_reports_presence_and_size(tmp_path: Path) -> None:
    """`check` lists each component, present or missing (with the missing files), the room it
    takes in bytes, the total; exit code 0 when complete, 1 otherwise with the download command.
    A layout that differs from T001's (an ONNX copy, another revision, an unknown folder) is
    reported, never deleted; a wrong revision makes the component missing."""
    root = tmp_path / "models"
    write_t001_layout(root)

    code, text = run_check(root)
    assert code == 0, text
    for label in ("bge-m3", "Heron", "TableFormer", "RapidOCR"):
        assert label in text
    assert text.count("présent") == 4
    assert f"{len(BGE_FILES) * 10} octets" in text
    assert f"Total : {len(T001_LAYOUT) * 10} octets" in text
    assert "inattendu" not in text

    (root / "docling" / "RapidOcr" / "ppocrv6_dict.txt").unlink()
    write_files(root, [f"bge-m3/{BGE_REVISION}/onnx/model.onnx", "bge-m3/main/config.json", "x/y"])
    code, text = run_check(root)
    assert code == 1
    assert "absent" in text and "ppocrv6_dict.txt" in text
    assert "uv run python -m app.ingestion.local_models download" in text
    for unexpected in (f"bge-m3/{BGE_REVISION}/onnx", "bge-m3/main", "x"):
        assert f"inattendu : {unexpected}" in text
    assert (root / "x" / "y").is_file()  # reported, never deleted
    assert not local_models.present(settings_for_tests(local_models_dir=root))

    write_files(root, ["docling/RapidOcr/ppocrv6_dict.txt"])
    trees = root / "docling" / "docling-project--docling-layout-heron" / ".cache/huggingface/trees"
    (trees / f"{HERON_REVISION}.json").rename(trees / "0123abcd.json")
    code, text = run_check(root)
    assert code == 1
    assert "révision" in text


@pytest.mark.parametrize("missing", ["bge-m3", "heron", "tableformer", "rapidocr"])
def test_present_needs_every_component(tmp_path: Path, missing: str) -> None:
    """The worker's startup check: one missing component is enough to refuse."""
    root = tmp_path / "models"
    skip: dict[str, list[str]] = {
        "bge-m3": BGE_FILES[3:4],
        "heron": HERON_FILES[1:2],
        "tableformer": TABLEFORMER_FILES[2:3],
        "rapidocr": RAPIDOCR_FILES[:1],
    }
    write_t001_layout(root, skip=skip[missing])
    settings = settings_for_tests(local_models_dir=root)

    assert not local_models.present(settings)
    message = local_models.missing_message(settings)
    assert "uv run python -m app.ingestion.local_models download" in message
    assert " Go" in message


MODEL_LIBRARIES = ("torch", "docling", "sentence_transformers", "huggingface_hub", "transformers")


def loaded_model_libraries(module: str) -> str:
    """In a fresh interpreter: import `module`, then list the model libraries it loaded."""
    code = (
        f"import importlib, sys; importlib.import_module({module!r}); "
        f"print(sorted(m for m in {MODEL_LIBRARIES!r} if m in sys.modules))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
        cwd=BACKEND_DIR,
    )
    return result.stdout.strip()


def test_module_imports_no_model_library() -> None:
    """Importing the command loads neither Docling, PyTorch, sentence-transformers nor the Hugging
    Face client: the real downloaders are imported when `download` runs only."""
    assert loaded_model_libraries("app.ingestion.local_models") == "[]"
