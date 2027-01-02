"""The ONLY place a chat model is built (constitution V, ADR-0004 point 2).

One explicit LangChain integration per provider, with the generation settings fixed by the
catalog entry (FR-6): never a temperature, a top_p, a tool_choice or a thinking budget, for any
model. The key is passed explicitly from `Settings` (a `SecretStr`): pydantic-settings reads
`.env` into `Settings` but does not export it to `os.environ`, where the SDKs would otherwise look.

Agents never build a model: they receive one built here, through a `ModelFactory`.
"""

from collections.abc import Callable
from typing import Any, Final

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from app.core.config import Settings
from app.core.llm.catalog import ModelEntry, Provider, model_status

ModelFactory = Callable[[ModelEntry], BaseChatModel]

# The setting that makes each provider "configured" (named in error messages, never its value).
_CONFIGURATION_VARIABLE: dict[Provider, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "google_genai": "GOOGLE_API_KEY",
    "openai": "OPENAI_API_KEY",
    "ollama": "OLLAMA_BASE_URL",
}


EXTERNAL_PREFIX: Final = "ext_"
"""The names of the tools of external servers (specs 024 and 057), as a model sees them."""


class _Gemini(ChatGoogleGenerativeAI):
    """`langchain-google-genai` rewrites the parameters of a tool for the `parameters` field, and
    requires there what a server calls optional, below the root. Gemini also reads JSON Schema as it
    is: the tools of external servers go that way, the others as before (spec 057)."""

    def _format_tools(self, tools: Any = None, functions: Any = None) -> list[Any] | None:
        formatted = super()._format_tools(tools, functions)
        schemas = {
            tool["function"]["name"]: tool["function"].get("parameters")
            for tool in tools or ()
            if isinstance(tool, dict) and isinstance(tool.get("function"), dict)
        }
        for tool in formatted or ():
            for declared in getattr(tool, "function_declarations", None) or ():
                schema = schemas.get(declared.name)
                if schema and (declared.name or "").startswith(EXTERNAL_PREFIX):
                    declared.parameters = None
                    declared.parameters_json_schema = schema
        return formatted


_EFFORTS: Final = ("low", "medium", "high", "xhigh", "max")


def _effort(entry: ModelEntry, settings: Settings) -> str:
    """`LLM_EFFORT`, or less for a call that asks for less: never more."""
    asked = entry.reasoning if isinstance(entry.reasoning, str) else settings.llm_effort
    return min(asked, settings.llm_effort, key=_EFFORTS.index)


def get_chat_model(entry: ModelEntry, settings: Settings) -> BaseChatModel:
    """Build the chat model of `entry`. Refuses an entry that is not available (FR-4)."""
    status = model_status(entry, settings)
    if status == "retired":
        raise RuntimeError(f"Model {entry.id!r} is retired: it can no longer be used.")
    if status == "provider_not_configured":
        raise RuntimeError(
            f"Model {entry.id!r}: provider {entry.provider!r} is not configured "
            f"(set {_CONFIGURATION_VARIABLE[entry.provider]} in .env, see .env.example)."
        )
    max_tokens = min(entry.max_output_tokens, settings.llm_max_tokens)

    match entry.provider:
        case "anthropic":
            # Opus 5.5: adaptive thinking, depth controlled by the effort. Never temperature,
            # budget_tokens, thinking disabled or a forced tool_choice (HTTP 400).
            return ChatAnthropic(  # type: ignore[call-arg]  # pydantic aliases
                model=entry.model_name,
                api_key=_key(settings.anthropic_api_key),
                max_tokens=max_tokens,
                thinking={"type": "adaptive"},
                output_config={"effort": _effort(entry, settings)},
                streaming=True,
                **_optional(base_url=settings.anthropic_base_url, max_retries=entry.max_retries),
            )
        case "google_genai":
            return _Gemini(  # type: ignore[call-arg]  # pydantic aliases
                model=entry.model_name,
                api_key=_key(settings.google_api_key),
                max_tokens=max_tokens,
                thinking_level=_level(entry),
                # Not the client's own default (0.7, sent to a model it does not know yet).
                temperature=None,
                streaming=True,
                **_optional(base_url=settings.google_base_url, max_retries=entry.max_retries),
            )
        case "openai":
            return ChatOpenAI(  # type: ignore[call-arg]  # pydantic aliases
                model=entry.model_name,
                api_key=_key(settings.openai_api_key),
                max_tokens=max_tokens,
                reasoning_effort=_level(entry),
                use_responses_api=False,  # Chat Completions
                streaming=True,
                **_optional(base_url=settings.openai_base_url, max_retries=entry.max_retries),
            )
        case "ollama":
            # No `max_tokens` (it is `num_predict`), no `streaming` (always streams), no
            # `max_retries` (the client never retries), no `timeout` (if one becomes necessary:
            # `client_kwargs={"timeout": ...}`).
            return ChatOllama(
                model=entry.model_name,
                base_url=settings.ollama_base_url,
                num_ctx=entry.context_window,
                num_predict=max_tokens,
                reasoning=bool(entry.reasoning),
            )


def _level(entry: ModelEntry) -> Any:
    if not isinstance(entry.reasoning, str):
        raise RuntimeError(f"Model {entry.id!r}: its catalog entry must fix a reasoning level.")
    return entry.reasoning


def _optional(**values: str | int | None) -> dict[str, Any]:
    """Only the settings that are set: an unset base URL keeps the client's own endpoint, an unset
    `max_retries` keeps the SDK's default."""
    return {name: value for name, value in values.items() if value is not None}


def _key(key: SecretStr | None) -> SecretStr:
    # `model_status` already refused an unconfigured provider.
    assert key is not None
    return key
