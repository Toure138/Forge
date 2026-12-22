"""The only path to a chat model (constitution V, ADR-0004): catalog, factory, provider errors.

Provider packages (`langchain_anthropic`, `langchain_google_genai`, `langchain_openai`,
`langchain_ollama`) are imported only inside this package (`tests/test_single_model_path.py`).
"""

from app.core.llm.catalog import PLATFORM_CATALOG, Catalog, ModelEntry, model_status
from app.core.llm.errors import ProviderErrorCategory, classify_provider_error
from app.core.llm.factory import get_chat_model

__all__ = [
    "PLATFORM_CATALOG",
    "Catalog",
    "ModelEntry",
    "ProviderErrorCategory",
    "classify_provider_error",
    "get_chat_model",
    "model_status",
]
