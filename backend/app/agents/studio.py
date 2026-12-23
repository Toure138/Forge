"""Graph entry points for LangGraph Studio (`uv run langgraph dev`).

The LangGraph server manages persistence itself, so graphs are built
WITHOUT a checkpointer here. Add one line per agent registered in
app/agents/registry.py.

`rag_graph` and `analyst_graph` can be seen, not run: a run needs a context that Studio does not
provide. For `rag_graph`, a `RagContext` (the search bound to an organization, a user, readable
bases and a question's vector); without one the run fails before any model call: `RetrievalError`
at `retrieve` with no context, `TypeError` from LangGraph for a context given as a dict. For
`analyst_graph`, the access and the meter of a person (`agents/analyst/context.py`): `TypeError`.
"""

from app.agents.analyst import graph as analyst
from app.agents.assistant import graph as assistant
from app.agents.blocks.limits import OUTPUT_TOKENS
from app.agents.rag import graph as rag
from app.core.config import get_settings
from app.core.llm import PLATFORM_CATALOG, bounded, get_chat_model

_settings = get_settings()
# The platform default model (`LLM_MODEL`, an id of the catalog).
_entry = PLATFORM_CATALOG.require(_settings.llm_model)
_model = get_chat_model(_entry, _settings)

assistant_graph = assistant.build(_model, checkpointer=None)
rag_graph = rag.build(_model, checkpointer=None)
analyst_graph = analyst.build(get_chat_model(bounded(_entry, OUTPUT_TOKENS), _settings))
