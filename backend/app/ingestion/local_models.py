"""The local models of the ingestion: download once, then check (spec 004, FR-30, FR-75; plan P7 and
« Scripts », amended after T001; T036).

    uv run python -m app.ingestion.local_models download   # network needed, ≈ 2.9 GB
    uv run python -m app.ingestion.local_models check      # what is there, and the room it takes

Layout under `LOCAL_MODELS_DIR` (default `data/models/`, git-ignored), as measured in T001:

- `bge-m3/<revision>/`: bge-m3 at its pinned revision (`EMBEDDING_MODEL_REVISION`), by
  `huggingface_hub.snapshot_download` with the plan's `allow_patterns` and
  `ignore_patterns=["onnx/*"]` (the ONNX copy of 2.27 GB is never fetched);
- `docling/docling-project--docling-layout-heron/`: Docling's layout model Heron, at its pinned
  revision (Docling itself would take `main`);
- `docling/docling-project--docling-models/`: TableFormer (`v2.3.0`, fixed by Docling);
- `docling/RapidOcr/`: RapidOCR `torch` models (from ModelScope).

`check` reads the disk only: each component is present when its files are there and, for the
pinned repositories, when the snapshot of the expected revision is recorded
(`.cache/huggingface/trees/<revision>.json`). Anything else found in the layout is reported as
unexpected and never deleted. `download` fetches the missing components only: nothing present is
fetched again. `present(settings)` is the worker's startup check (no model is loaded).

The real downloaders (Hugging Face, Docling) are imported inside `download` only: importing this
module loads no model library. Console messages are in French (they are read by the operator).
"""

import argparse
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from app.core.config import RERANK_MODEL_FOLDER, Settings, get_settings

DOWNLOAD_COMMAND: Final = "uv run python -m app.ingestion.local_models download"
CHECK_COMMAND: Final = "uv run python -m app.ingestion.local_models check"

BGE_M3_ALLOW_PATTERNS: Final = [
    "*.json",
    "pytorch_model.bin",
    "sentencepiece.bpe.model",
    "1_Pooling/*",
    "modules.json",
]
BGE_M3_IGNORE_PATTERNS: Final = ["onnx/*"]
HERON_REPO: Final = "docling-project/docling-layout-heron"
HERON_REVISION: Final = "8f39ad3c0b4c58e9c2d2c84a38465abf757272d8"
HERON_FOLDER: Final = "docling-project--docling-layout-heron"
TABLEFORMER_FOLDER: Final = "docling-project--docling-models"
RAPIDOCR_FOLDER: Final = "RapidOcr"
RAPIDOCR_MODELS: Final = ["torch:ch"]

_TREES = Path(".cache") / "huggingface" / "trees"


@dataclass(frozen=True)
class Component:
    key: str
    label: str
    folder: Path  # relative to LOCAL_MODELS_DIR
    files: tuple[str, ...]  # relative to `folder`
    revision: str | None  # pinned revision, checked on disk
    expected_bytes: int  # measured in T001


def components(settings: Settings) -> tuple[Component, ...]:
    revision = settings.embedding_model_revision
    return (
        Component(
            key="bge-m3",
            label=f"bge-m3 ({settings.embedding_model} @ {revision[:8]})",
            folder=Path("bge-m3") / revision,
            files=(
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
            ),
            revision=revision,
            expected_bytes=2_293_322_212,
        ),
        Component(
            key="heron",
            label=f"Docling : mise en page Heron (@ {HERON_REVISION[:8]})",
            folder=Path("docling") / HERON_FOLDER,
            files=("config.json", "model.safetensors", "preprocessor_config.json"),
            revision=HERON_REVISION,
            expected_bytes=171_658_996,
        ),
        Component(
            key="tableformer",
            label="Docling : TableFormer",
            folder=Path("docling") / TABLEFORMER_FOLDER,
            files=tuple(
                f"model_artifacts/tableformer/{name}"
                for name in (
                    "accurate/tableformer_accurate.safetensors",
                    "accurate/tm_config.json",
                    "fast/tableformer_fast.safetensors",
                    "fast/tm_config.json",
                )
            ),
            revision=None,
            expected_bytes=358_211_664,
        ),
        Component(
            key="rapidocr",
            label="Docling : RapidOCR (torch)",
            folder=Path("docling") / RAPIDOCR_FOLDER,
            files=(
                "PP-OCRv6_det_small.pth",
                "PP-OCRv6_rec_small.pth",
                "ch_ppocr_mobile_v2.0_cls_mobile.pth",
                "ppocrv6_dict.txt",
            ),
            revision=None,
            expected_bytes=32_238_329,
        ),
    )


@dataclass(frozen=True)
class ComponentState:
    component: Component
    missing_files: tuple[str, ...]
    revision_found: bool
    size_bytes: int

    @property
    def present(self) -> bool:
        return not self.missing_files and self.revision_found


@dataclass(frozen=True)
class Report:
    root: Path
    states: tuple[ComponentState, ...]
    unexpected: tuple[str, ...]  # relative paths, reported and never deleted

    @property
    def complete(self) -> bool:
        return all(state.present for state in self.states)

    @property
    def missing(self) -> tuple[Component, ...]:
        return tuple(state.component for state in self.states if not state.present)

    @property
    def size_bytes(self) -> int:
        return sum(state.size_bytes for state in self.states)


def _size(folder: Path) -> int:
    total = 0
    for directory, _, names in os.walk(folder):
        for name in names:
            try:
                total += (Path(directory) / name).stat().st_size
            except OSError:
                continue
    return total


def _entries(folder: Path) -> list[str]:
    try:
        return sorted(entry.name for entry in os.scandir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return []


def _unexpected(root: Path, settings: Settings) -> tuple[str, ...]:
    revision = settings.embedding_model_revision
    expected = {
        Path("."): {"bge-m3", "docling", RERANK_MODEL_FOLDER},
        Path("bge-m3"): {revision},
        Path("docling"): {HERON_FOLDER, TABLEFORMER_FOLDER, RAPIDOCR_FOLDER},
    }
    found = [
        (folder / name).as_posix()
        for folder, names in expected.items()
        for name in _entries(root / folder)
        if name not in names
    ]
    onnx = Path("bge-m3") / revision / "onnx"
    if (root / onnx).exists():
        found.append(onnx.as_posix())  # the ONNX copy (2.27 GB) was never wanted
    return tuple(found)


def check(settings: Settings) -> Report:
    """What is on the disk (reads only: never downloads, never deletes)."""
    root = Path(settings.local_models_dir)
    states = []
    for component in components(settings):
        folder = root / component.folder
        missing = tuple(name for name in component.files if not (folder / name).is_file())
        revision_found = component.revision is None or (
            (folder / _TREES / f"{component.revision}.json").is_file()
        )
        states.append(ComponentState(component, missing, revision_found, _size(folder)))
    return Report(root=root, states=tuple(states), unexpected=_unexpected(root, settings))


def present(settings: Settings) -> bool:
    """The worker's startup check (FR-30): every component is there (no model is loaded)."""
    return check(settings).complete


def _gb(size: int) -> str:
    return f"{size / 1e9:.1f}".replace(".", ",") + " Go"


def _bytes(size: int) -> str:
    return f"{size:,}".replace(",", "\N{NO-BREAK SPACE}") + " octets"


def missing_message(settings: Settings) -> str:
    """Why the worker refuses to start: the missing components, the command and its size."""
    report = check(settings)
    missing = report.missing
    names = ", ".join(c.key for c in missing) or "aucun"
    size = sum(c.expected_bytes for c in missing)
    return (
        f"Modèles locaux absents ou incomplets ({names}) dans {report.root} : lancez "
        f"`{DOWNLOAD_COMMAND}` (environ {_gb(size)}). État détaillé : `{CHECK_COMMAND}`."
    )


def describe(report: Report) -> list[str]:
    lines = [f"Modèles locaux dans {report.root} :"]
    for state in report.states:
        if state.present:
            status = "présent"
        elif state.missing_files:
            status = "absent (fichiers manquants : " + ", ".join(state.missing_files) + ")"
        else:
            status = f"absent (révision {state.component.revision} non trouvée)"
        lines.append(
            f"  - {state.component.label} : {status} ; "
            f"{_bytes(state.size_bytes)} ({_gb(state.size_bytes)})"
        )
    for path in report.unexpected:
        lines.append(f"  inattendu : {path} (laissé en place)")
    lines.append(f"Total : {_bytes(report.size_bytes)} ({_gb(report.size_bytes)}).")
    if report.complete:
        lines.append("État : complet.")
    else:
        size = sum(c.expected_bytes for c in report.missing)
        lines.append(f"État : incomplet. Lancez `{DOWNLOAD_COMMAND}` (environ {_gb(size)}).")
    return lines


@dataclass(frozen=True)
class Downloaders:
    """The real downloaders, or fakes in the tests (no network there)."""

    snapshot_download: Callable[..., Any]
    docling_models: Callable[..., Any]
    heron: Callable[..., Any]

    @classmethod
    def real(cls) -> "Downloaders":
        # Imported here only: importing this module loads no model library.
        from docling.models.utils.hf_model_download import download_hf_model
        from docling.utils.model_downloader import download_models
        from huggingface_hub import snapshot_download

        return cls(
            snapshot_download=snapshot_download,
            docling_models=download_models,
            heron=download_hf_model,
        )


def download(
    settings: Settings,
    *,
    downloaders: Downloaders | None = None,
    out: Callable[[str], None] = print,
) -> Report:
    """Fetch the missing components (network needed); nothing present is fetched again, nothing
    found is deleted. Returns the report after the download."""
    root = Path(settings.local_models_dir)
    before = check(settings)
    missing = {component.key for component in before.missing}
    if not missing:
        out("Modèles locaux déjà présents : rien à télécharger.")
        for line in describe(before):
            out(line)
        return before
    for path in before.unexpected:
        out(f"Disposition inattendue (laissée en place) : {path}")
    size = sum(c.expected_bytes for c in before.missing)
    out(f"Téléchargement de {', '.join(sorted(missing))} dans {root} (environ {_gb(size)}).")
    fetch = downloaders if downloaders is not None else Downloaders.real()
    if "bge-m3" in missing:
        fetch.snapshot_download(
            repo_id=settings.embedding_model,
            revision=settings.embedding_model_revision,
            local_dir=root / "bge-m3" / settings.embedding_model_revision,
            allow_patterns=list(BGE_M3_ALLOW_PATTERNS),
            ignore_patterns=list(BGE_M3_IGNORE_PATTERNS),
        )
    if {"tableformer", "rapidocr"} & missing:
        with_rapidocr = "rapidocr" in missing
        fetch.docling_models(
            output_dir=root / "docling",
            progress=True,
            with_layout=False,  # Heron below, at its pinned revision
            with_tableformer="tableformer" in missing,
            with_code_formula=False,
            with_picture_classifier=False,
            with_rapidocr=with_rapidocr,
            rapidocr_models=list(RAPIDOCR_MODELS) if with_rapidocr else None,
        )
    if "heron" in missing:
        fetch.heron(
            repo_id=HERON_REPO,
            revision=HERON_REVISION,
            local_dir=root / "docling" / HERON_FOLDER,
            progress=True,
        )
    after = check(settings)
    for line in describe(after):
        out(line)
    return after


def run(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    out: Callable[[str], None] = print,
) -> int:
    """The command: 0 when the models are complete (after `download`, or as `check` finds them),
    1 otherwise."""
    parser = argparse.ArgumentParser(prog="python -m app.ingestion.local_models")
    parser.add_argument("action", choices=("download", "check"))
    arguments = parser.parse_args(argv)
    settings = settings if settings is not None else get_settings()
    if arguments.action == "download":
        report = download(settings, out=out)
    else:
        report = check(settings)
        for line in describe(report):
            out(line)
    return 0 if report.complete else 1


if __name__ == "__main__":
    sys.exit(run())
