"""Graph entry points for LangGraph Studio (`uv run langgraph dev`).

The LangGraph server manages persistence itself, so graphs are built
WITHOUT a checkpointer here. Add one line per agent registered in
app/agents/registry.py.

`rag_graph` can be seen, not run: a run needs a `RagContext` (the search bound to an
organization, a user, readable bases and a question's vector), which Studio does not provide.
Without one the run fails before any model call: `RetrievalError` at `retrieve` with no context,
`TypeError` from LangGraph for a context given as a dict.
"""

from app.agents.assistant import graph as assistant
from app.agents.rag import graph as rag
from app.core.config import get_settings
from app.core.llm import PLATFORM_CATALOG, get_chat_model

_settings = get_settings()
# The platform default model (`LLM_MODEL`, an id of the catalog).
_model = get_chat_model(PLATFORM_CATALOG.require(_settings.llm_model), _settings)

assistant_graph = assistant.build(_model, checkpointer=None)
rag_graph = rag.build(_model, checkpointer=None)
