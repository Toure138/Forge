"""Graph entry points for LangGraph Studio (`uv run langgraph dev`).

The LangGraph server manages persistence itself, so graphs are built
WITHOUT a checkpointer here. Add one line per agent registered in
app/agents/registry.py.
"""

from app.agents.assistant import graph as assistant
from app.core.config import get_settings
from app.core.llm import PLATFORM_CATALOG, get_chat_model

_settings = get_settings()
# The platform default model (`LLM_MODEL`, an id of the catalog).
_model = get_chat_model(PLATFORM_CATALOG.require(_settings.llm_model), _settings)

assistant_graph = assistant.build(_model, checkpointer=None)
