"""One path to the model (spec 003, T010; AC-34 « paquets » and « constructeur », constitution V).

An AST scan of `app/`: the provider packages are imported only under `app/core/llm/`;
`get_chat_model` is referenced only by the application factory (`app/main.py`) and LangGraph
Studio (`app/agents/studio.py`), and its result by the registry too (spec 013);
`init_chat_model` is never used; the decision of the model of a
run (`model_gateway.decide`) is referenced only by the agent routes (T024, plan RP4).

Spec 006 (T021, P1): a Google host (`*.googleapis.com`, `*.google.com`, `*.googleusercontent.com`)
is named, in a string of the code, only under `app/drive/` and in `app/auth/google.py` (the
sign-in): no other module talks to Google.
"""

import ast
import json
import os
import re
import subprocess
import sys
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parents[1] / "app"
CORE_LLM = ("app", "core", "llm")
PROVIDER_PACKAGES = frozenset(
    {
        "langchain_anthropic",
        "langchain_google_genai",
        "langchain_openai",
        "langchain_ollama",
        "anthropic",
        "openai",
        "google.genai",
        "ollama",
    }
)
CONSTRUCTOR = "get_chat_model"
CONSTRUCTOR_USERS = frozenset({"app.main", "app.agents.studio"})
# Spec 013 (ADR-0015): what gives a bare model, that no account pays for. The registry alone
# receives the factory, and gives the agents a `MeteredModel`. LangGraph Studio is a tool of the
# developer, out of the limits.
BARE_MODEL = (CONSTRUCTOR, "ModelFactory", "model_factory", "_model_factory", "_model_client")
BARE_MODEL_USERS = CONSTRUCTOR_USERS | {"app.agents.registry"}
FORBIDDEN = "init_chat_model"
DECISION = "decide"
DECISION_MODULES = frozenset({"app.services.model_gateway", "app.api.routes.agents"})


def _is_provider_module(module: str) -> bool:
    return any(module == p or module.startswith(f"{p}.") for p in PROVIDER_PACKAGES)


@dataclass
class ModelPathFinder(ast.NodeVisitor):
    """Records provider imports, references to the constructor (`get_chat_model`, or another name
    given as `constructor`, e.g. `decide`) and uses of `init_chat_model`."""

    constructor: str = CONSTRUCTOR
    provider_imports: list[str] = field(default_factory=list)
    constructor_refs: list[int] = field(default_factory=list)
    forbidden_refs: list[int] = field(default_factory=list)

    def _name(self, name: str, line: int) -> None:
        if name == self.constructor:
            self.constructor_refs.append(line)
        if name == FORBIDDEN:
            self.forbidden_refs.append(line)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if _is_provider_module(alias.name):
                self.provider_imports.append(alias.name)
            self._name(alias.name.rsplit(".", 1)[-1], node.lineno)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        for alias in node.names:
            if _is_provider_module(module) or _is_provider_module(f"{module}.{alias.name}"):
                self.provider_imports.append(f"{module}.{alias.name}")
            self._name(alias.name, node.lineno)

    def visit_Name(self, node: ast.Name) -> None:
        self._name(node.id, node.lineno)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        self._name(node.attr, node.lineno)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        # importlib.import_module("langchain_openai") / __import__("openai") / getattr(m, "…")
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                if name in {"import_module", "__import__"} and _is_provider_module(arg.value):
                    self.provider_imports.append(arg.value)
                if name in {"getattr", "import_module", "__import__"}:
                    self._name(arg.value, node.lineno)
        self.generic_visit(node)


def scan(source: str, constructor: str = CONSTRUCTOR) -> ModelPathFinder:
    finder = ModelPathFinder(constructor=constructor)
    finder.visit(ast.parse(source))
    return finder


def _app_modules() -> list[tuple[str, Path]]:
    modules = []
    for path in sorted(APP_DIR.rglob("*.py")):
        parts = path.relative_to(APP_DIR.parent).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        modules.append((".".join(parts), path))
    return modules


def _in_core_llm(module: str) -> bool:
    return tuple(module.split("."))[: len(CORE_LLM)] == CORE_LLM


def provider_import_violations(modules: list[tuple[str, str]]) -> dict[str, list[str]]:
    return {
        module: found
        for module, source in modules
        if not _in_core_llm(module) and (found := scan(source).provider_imports)
    }


def constructor_violations(modules: list[tuple[str, str]]) -> dict[str, list[int]]:
    return {
        module: lines
        for module, source in modules
        if not _in_core_llm(module)
        and module not in CONSTRUCTOR_USERS
        and (lines := scan(source).constructor_refs)
    }


def bare_model_violations(modules: list[tuple[str, str]]) -> dict[str, list[int]]:
    return {
        module: lines
        for module, source in modules
        if not _in_core_llm(module)
        and module not in BARE_MODEL_USERS
        and (lines := [n for name in BARE_MODEL for n in scan(source, name).constructor_refs])
    }


def decision_violations(modules: list[tuple[str, str]]) -> dict[str, list[int]]:
    return {
        module: lines
        for module, source in modules
        if module not in DECISION_MODULES and (lines := scan(source, DECISION).constructor_refs)
    }


def forbidden_violations(modules: list[tuple[str, str]]) -> dict[str, list[int]]:
    return {module: lines for module, source in modules if (lines := scan(source).forbidden_refs)}


def _sources() -> list[tuple[str, str]]:
    return [(module, path.read_text(encoding="utf-8")) for module, path in _app_modules()]


SYNTHETIC_PROVIDER_IMPORTS = [
    "import langchain_openai",
    "import langchain_anthropic as la",
    "from langchain_google_genai import ChatGoogleGenerativeAI",
    "from langchain_ollama.chat_models import ChatOllama",
    "import openai",
    "from anthropic import Anthropic",
    "from google import genai",
    "import google.genai.types",
    "from ollama import Client",
    "import importlib\nimportlib.import_module('langchain_openai')",
]
SYNTHETIC_CONSTRUCTOR = [
    "from app.core.llm import get_chat_model\nget_chat_model(entry, settings)",
    "from app.core import llm\nllm.get_chat_model(entry, settings)",
    "from app.core.llm.factory import get_chat_model as build",
    "import app.core.llm\nf = app.core.llm.get_chat_model",
    "from app.core import llm\ngetattr(llm, 'get_chat_model')",
]
SYNTHETIC_FORBIDDEN = [
    "from langchain.chat_models import init_chat_model",
    "import langchain.chat_models as cm\ncm.init_chat_model('openai:gpt-5.5')",
]
ALLOWED = [
    "from app.core.llm import PLATFORM_CATALOG, ModelEntry",
    "provider = 'openai'  # a Literal value, not an import",
    "from app.core.llm.catalog import Provider",
    "import google.auth",
    "from langchain_core.language_models import BaseChatModel",
]


@pytest.mark.parametrize(
    "source", SYNTHETIC_PROVIDER_IMPORTS + SYNTHETIC_CONSTRUCTOR + SYNTHETIC_FORBIDDEN
)
def test_finder_flags_synthetic_violations(source: str) -> None:
    """Guard: each synthetic excerpt, placed outside `app/core/llm/` (in a route), is flagged."""
    modules = [("app.api.routes.synthetic", source)]
    flagged = (
        provider_import_violations(modules)
        or constructor_violations(modules)
        or forbidden_violations(modules)
    )
    assert flagged, source


@pytest.mark.parametrize("source", ALLOWED)
def test_finder_lets_allowed_code_through(source: str) -> None:
    modules = [("app.api.routes.synthetic", source)]
    assert not provider_import_violations(modules)
    assert not constructor_violations(modules)
    assert not forbidden_violations(modules)


def test_finder_allows_core_llm_and_the_constructor_users() -> None:
    assert not provider_import_violations([("app.core.llm.factory", "import langchain_openai")])
    for module in CONSTRUCTOR_USERS:
        assert not constructor_violations([(module, "from app.core.llm import get_chat_model")])
    # init_chat_model is forbidden everywhere, even in app/core/llm/.
    assert forbidden_violations([("app.core.llm.factory", SYNTHETIC_FORBIDDEN[0])])


def test_scan_covers_the_app_package() -> None:
    modules = dict(_app_modules())
    assert {
        "app.main",
        "app.agents.studio",
        "app.core.llm.factory",
        "app.api.routes.agents",
    } <= set(modules)


def test_provider_packages_imported_only_in_core_llm() -> None:
    assert provider_import_violations(_sources()) == {}
    # And the factory really is where they are imported (the scan sees them).
    factory = dict(_sources())["app.core.llm.factory"]
    assert {"langchain_anthropic.ChatAnthropic", "langchain_openai.ChatOpenAI"} <= set(
        scan(factory).provider_imports
    )


def test_get_chat_model_called_only_by_app_factory_and_studio() -> None:
    assert constructor_violations(_sources()) == {}
    sources = dict(_sources())
    for module in CONSTRUCTOR_USERS:
        assert scan(sources[module]).constructor_refs, f"{module} no longer uses {CONSTRUCTOR}"


SYNTHETIC_BARE_MODEL = [
    *SYNTHETIC_CONSTRUCTOR,
    "from app.core.llm.factory import ModelFactory\ndef run(models: ModelFactory): ...",
    "from app.core.llm import factory\nmodels: factory.ModelFactory",
    "graph = analyst.build(request.app.state.registry._model_client(entry))",
    "getattr(run.state.registry, '_model_client')(entry)",
    "from app.main import model_factory",
]


def test_no_agent_gets_a_bare_model() -> None:
    """Spec 013, FR-8, AC-6: only the application factory, the registry and LangGraph Studio
    handle a model that no account pays for, or what builds one. Anywhere else (a route, the
    runs of the Analyst, an agent, a service), each excerpt is flagged."""
    for module in ("app.api.routes.agents", "app.api.analysis_runs", "app.agents.rag.graph"):
        for source in SYNTHETIC_BARE_MODEL:
            assert bare_model_violations([(module, source)]), (module, source)
        assert not bare_model_violations(
            [(module, "graph = request.app.state.registry.get(name, entry, account)")]
        )
    sources = _sources()
    assert bare_model_violations(sources) == {}
    for module in BARE_MODEL_USERS:  # the scan does see them where they are
        assert any(scan(dict(sources)[module], n).constructor_refs for n in BARE_MODEL), module
    # An agent is built in one place, on what the registry wraps.
    for module, source in sources:
        if module not in BARE_MODEL_USERS:
            assert not re.search(r"\b(spec|assistant|rag|analyst|workflow)\.build\(", source), (
                module
            )


def test_init_chat_model_is_never_used() -> None:
    assert forbidden_violations(_sources()) == {}


SYNTHETIC_DECISION = [
    "from app.services.model_gateway import decide\ndecide(rules=r)",
    "from app.services import model_gateway\nmodel_gateway.decide(rules=r)",
    "from app.services.model_gateway import decide as choose",
    "from app.services import model_gateway\ngetattr(model_gateway, 'decide')",
]


@pytest.mark.parametrize("source", SYNTHETIC_DECISION)
def test_decision_finder_flags_synthetic_callers(source: str) -> None:
    """Guard: `decide` referenced outside the agent routes (here, in the rules routes or in the
    registry, which could then pick a model by themselves) is flagged."""
    for module in ("app.api.routes.models", "app.agents.registry"):
        assert decision_violations([(module, source)]), (module, source)
    assert not decision_violations([("app.api.routes.agents", source)])


def test_decide_called_only_by_agent_routes() -> None:
    """AC-34 (third check), FR-30: the model of a run is decided in one place, called by the agent
    routes only (and defined in `app.services.model_gateway`)."""
    assert decision_violations(_sources()) == {}
    assert scan(dict(_sources())["app.api.routes.agents"], DECISION).constructor_refs


# --- local models (spec 004, T038; P18, P20): built in `app/ingestion/` only --------------------

INGESTION = ("app", "ingestion")
LOCAL_MODEL_PACKAGES = frozenset(
    {"torch", "sentence_transformers", "transformers", "docling", "docling_core"}
)


@dataclass
class LocalModelImports(ast.NodeVisitor):
    """Records the imports of the local model libraries (statements, `import_module`,
    `__import__`)."""

    found: list[str] = field(default_factory=list)

    def _check(self, module: str) -> None:
        if any(module == p or module.startswith(f"{p}.") for p in LOCAL_MODEL_PACKAGES):
            self.found.append(module)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._check(alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level == 0 and node.module:
            self._check(node.module)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name in {"import_module", "__import__"}:
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    self._check(arg.value)
        self.generic_visit(node)


def _in_ingestion(module: str) -> bool:
    return tuple(module.split("."))[: len(INGESTION)] == INGESTION


def local_model_imports(source: str) -> list[str]:
    finder = LocalModelImports()
    finder.visit(ast.parse(source))
    return finder.found


def local_model_violations(modules: list[tuple[str, str]]) -> dict[str, list[str]]:
    return {
        module: found
        for module, source in modules
        if not _in_ingestion(module) and (found := local_model_imports(source))
    }


SYNTHETIC_LOCAL_MODELS = [
    "import torch",
    "from torch import nn",
    "import sentence_transformers",
    "from sentence_transformers import SentenceTransformer",
    "from docling.document_converter import DocumentConverter",
    "import docling_core.types.doc as d",
    "from transformers import AutoTokenizer",
    "def lazy():\n    from sentence_transformers import SentenceTransformer as M\n    return M",
    "import importlib\nimportlib.import_module('torch')",
    "__import__('sentence_transformers')",
]


@pytest.mark.parametrize("source", SYNTHETIC_LOCAL_MODELS)
def test_local_model_finder_flags_synthetic_imports(source: str) -> None:
    """Guard: each excerpt is flagged in the API (a route, the application factory, a service)
    and in the core, and allowed under `app/ingestion/`."""
    for module in ("app.api.routes.search", "app.main", "app.services.search", "app.core.config"):
        assert local_model_violations([(module, source)]), (module, source)
    assert not local_model_violations([("app.ingestion.embedder", source)])


def test_local_model_finder_lets_other_imports_through() -> None:
    allowed = [
        "from app.ingestion.embedder import EmbeddingUnavailable",
        "import tokenizers",
        "from app.ingestion import docling_reader",
        "torch = 'a name, not an import'",
    ]
    for source in allowed:
        assert not local_model_violations([("app.api.routes.search", source)]), source


def test_local_models_built_only_in_ingestion() -> None:
    """P18, P20 (amended after T001): `sentence_transformers`, `docling` and `torch` (and their
    relatives) are imported under `app/ingestion/` only: the API loads no model."""
    sources = _sources()
    assert local_model_violations(sources) == {}
    # The scan does see them where they are.
    found = {module: local_model_imports(source) for module, source in sources}
    assert "docling.document_converter" in found["app.ingestion.docling_reader"]
    assert "sentence_transformers" in found["app.ingestion.embedder"]


TORCH_PROBE = """
import json, sys
import app.main
import app.ingestion.worker
import app.ingestion.embedding_service
print(json.dumps(sorted(
    m for m in ("torch", "sentence_transformers", "transformers", "docling") if m in sys.modules
)))
"""


def test_api_and_worker_never_import_torch(tmp_path: Path) -> None:
    """P18, P20 (amended after T001): the API (`app.main`), the worker and the client of the
    embedding service load neither PyTorch nor sentence-transformers: only the embedding service's
    `main` loads bge-m3. Checked in a fresh interpreter, without `.env`."""
    completed = subprocess.run(
        [sys.executable, "-c", TORCH_PROBE],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(APP_DIR.parent)},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == []


# --- spec 006 (T021, P1): only `app/drive/` (and the sign-in) talks to Google ---

GOOGLE_HOST = re.compile(
    r"(?i)(?<![a-z0-9-])(?:[a-z0-9-]+\.)*(?:googleapis|googleusercontent|google)\.com(?![a-z0-9-])"
)
GOOGLE_MODULES = frozenset({"app.auth.google"})
# Spec 042: names of sites whose pages the copilot refuses; compared, never called.
GOOGLE_NAMES = {
    "app.services.copilot_sites": {
        "passwords.google.com",
        "accounts.google.com",
        "myaccount.google.com",
    }
}
GOOGLE_PACKAGE = ("app", "drive")


def google_host_lines(source: str, names: Collection[str] = ()) -> list[int]:
    """Lines of the string constants (f-string parts and docstrings included) that name a Google
    host."""
    return sorted(
        {
            node.lineno
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and GOOGLE_HOST.search(node.value)
            and node.value not in names
        }
    )


def google_host_violations(modules: list[tuple[str, str]]) -> dict[str, list[int]]:
    return {
        module: lines
        for module, source in modules
        if module not in GOOGLE_MODULES
        and tuple(module.split("."))[: len(GOOGLE_PACKAGE)] != GOOGLE_PACKAGE
        and (lines := google_host_lines(source, GOOGLE_NAMES.get(module, ())))
    }


SYNTHETIC_GOOGLE_HOSTS = [
    'DRIVE = "https://www.googleapis.com/drive/v3"',
    'url = f"https://oauth2.googleapis.com/{path}"',
    'HOST = "WWW.GOOGLEAPIS.COM"',
    '"""Reads a file at drive.google.com."""',
    'links = ["https://lh3.googleusercontent.com/a/photo"]',
    'def f():\n    return "accounts.google.com"',
]


@pytest.mark.parametrize("source", SYNTHETIC_GOOGLE_HOSTS)
def test_google_host_finder_flags_synthetic_modules(source: str) -> None:
    """Garde vue rouge: a copy of a module outside `app/drive/` that names a Google host is
    flagged (see also the Journal of T021: mutation of `app/services/search.py`)."""
    assert google_host_violations([("app.services.copy_of_search", source)]) == {
        "app.services.copy_of_search": [1 if "def f" not in source else 2]
    }
    assert google_host_violations([("app.drive.copy", source)]) == {}


def test_google_host_finder_lets_other_strings_through() -> None:
    for source in (
        'NAME = "google"',
        'x = "notgoogle.company"',
        'y = "https://example.com/googleapis"',
        'z = "google_api_key"',
        "import langchain_google_genai",
    ):
        assert google_host_lines(source) == [], source


def test_only_the_drive_package_calls_google_hosts() -> None:
    """P1: Google's hosts are named only by `app/drive/` and the sign-in to Forge."""
    sources = _sources()
    assert google_host_violations(sources) == {}
    # The scan does see them where they are.
    found = {module for module, source in sources if google_host_lines(source)}
    assert {"app.drive.client", "app.drive.oauth", "app.drive.transport", "app.auth.google"} <= (
        found
    )
