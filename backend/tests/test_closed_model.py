import pytest
from langchain_core.messages import HumanMessage

from app.core.llm.closed import ClosedModel


@pytest.mark.asyncio
async def test_closed_model_never_calls_a_provider() -> None:
    model = ClosedModel()
    question = [HumanMessage(content="Never sent")]
    with pytest.raises(RuntimeError, match="read"):
        model.invoke(question)
    with pytest.raises(RuntimeError, match="read"):
        await model.ainvoke(question)
    with pytest.raises(RuntimeError, match="read"):
        list(model.stream(question))
    with pytest.raises(RuntimeError, match="read"):
        _ = [chunk async for chunk in model.astream(question)]
    bound = model.bind_tools([])
    with pytest.raises(RuntimeError, match="read"):
        bound.invoke(question)
