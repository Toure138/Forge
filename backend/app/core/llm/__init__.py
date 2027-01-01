"""The only path to a chat model (constitution V, ADR-0004): catalog, factory, provider errors,
the cost of a call (spec 012), and the metered model that every agent receives (spec 013).

Provider packages (`langchain_anthropic`, `langchain_google_genai`, `langchain_openai`,
`langchain_ollama`) are imported only inside this package (`tests/test_single_model_path.py`).
"""

from app.core.llm.catalog import PLATFORM_CATALOG, Catalog, ModelEntry, model_status
from app.core.llm.costs import (
    Tool,
    bounded,
    input_bytes,
    output_problem,
    refused_unbilled,
    reserved_micros,
    spent_micros,
    stopped_by_maximum,
)
from app.core.llm.errors import ProviderErrorCategory, SpendingError, classify_provider_error
from app.core.llm.factory import EXTERNAL_PREFIX, get_chat_model
from app.core.llm.metered import Account, MeteredModel

__all__ = [
    "EXTERNAL_PREFIX",
    "PLATFORM_CATALOG",
    "Account",
    "Catalog",
    "MeteredModel",
    "ModelEntry",
    "ProviderErrorCategory",
    "SpendingError",
    "Tool",
    "bounded",
    "classify_provider_error",
    "get_chat_model",
    "input_bytes",
    "model_status",
    "output_problem",
    "refused_unbilled",
    "reserved_micros",
    "spent_micros",
    "stopped_by_maximum",
]
