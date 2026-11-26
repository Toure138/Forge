from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.models import ModelId, ModelRef


class AgentInfo(BaseModel):
    name: str
    description: str


class RunRequest(BaseModel):
    # AC-6 (FR-6): the generation settings are fixed by the platform; a request that joins any
    # (temperature, top_p, thinking, tool_choice...) or any other unknown field is a 422.
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1)
    thread_id: UUID | None = Field(
        default=None,
        description=(
            "Id of one of the user's conversations with this agent, in the active organization, "
            "as returned by the server; omit to start a new conversation."
        ),
    )
    model_id: ModelId | None = Field(
        default=None,
        description=(
            "Model of a NEW conversation, among the usable models of the agent "
            "(`GET /agents/{name}/models`); omit it for the organization's default. For an "
            "existing conversation, omit it or give the conversation's own model (409 otherwise)."
        ),
    )


class RunResponse(BaseModel):
    thread_id: UUID  # serialized as a string: unchanged on the JSON side
    output: str
    model: ModelRef  # the conversation's model (FR-21)
