"""Model gateway: API contract (spec 003, plan « Contrat API »).

GET /api/organization/models  -> `OrganizationModels` (`models:read`)
PUT /api/organization/models  -> body `OrganizationModelsUpdate`, `OrganizationModels`
                                 (`models:manage`); since spec 004, both carry the models
                                 permitted for confidential knowledge bases (FR-53, FR-71)
GET /api/agents/{name}/models -> `UsableModels` (`agents:use`); since spec 004, with
                                 `knowledge_base_ids` for the RAG agent (confidential scope)

The literals below mirror the catalog (`app/core/llm/catalog.py`) and `MAX_ALLOWED_MODELS` the
CHECK constraint `ck_organizations_model_rules` (`app/db/tables.py`): `tests/test_model_schemas.py`
keeps them identical. A provider's key never appears in this contract: only `configured`
(FR-27, AC-31).
"""

from typing import Annotated, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

Provider = Literal["anthropic", "google_genai", "openai", "ollama"]
Capability = Literal["tools", "streaming", "reasoning", "vision"]
ModelStatus = Literal["available", "provider_not_configured", "retired"]
DataDestination = Literal["anthropic", "google", "openai", "platform"]
# FR-1 (amended 2026-11-29, review M1): a published price ("per_token", with its `cost`), a price
# not communicated yet ("unconfirmed", no figure), a model hosted by the platform ("platform").
ModelPricing = Literal["per_token", "unconfirmed", "platform"]

# "<provider>:<model name>"; the model name may contain a colon (`ollama:qwen3:1.7b`). Bounded, so
# that an id sent by a client (and journaled when refused) stays short and printable.
ModelId = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,32}:[A-Za-z0-9._:\-]{1,100}$")]

# Spec 038 (FR-6): what a model is for, chosen by the organization among its allowed ones.
Strength = Literal["fast", "balanced", "strong"]

# FR-10: 1 to 50 allowed models (same bound as the database constraint).
MAX_ALLOWED_MODELS: Final = 50


class ModelCost(BaseModel):
    """Indicative public price, in US dollars per million tokens."""

    input_usd_per_mtok: float
    output_usd_per_mtok: float


class CatalogModel(BaseModel):
    """An entry of the platform catalog, with its status computed from the configuration."""

    id: str
    provider: Provider
    display_name: str
    description: str  # in French, shown as is (plan R12)
    capabilities: list[Capability]  # sorted
    context_window: int
    pricing: ModelPricing
    cost: ModelCost | None  # non-null for "per_token" only
    data_destination: DataDestination
    status: ModelStatus

    @model_validator(mode="after")
    def _cost_only_for_published_price(self) -> Self:
        if (self.pricing == "per_token") != (self.cost is not None):
            raise ValueError("cost is given for pricing 'per_token', and only for it")
        return self


class OrganizationModel(CatalogModel):
    """A catalog entry and the active organization's rule about it. Anomaly (FR-24): `allowed`
    and `status != "available"`. `confidential` (spec 004, FR-53, FR-71): permitted for
    confidential knowledge bases; only an allowed model can be."""

    allowed: bool
    is_default: bool
    confidential: bool


class ProviderState(BaseModel):
    """Whether the platform has access to a provider: never any part of its key (AC-31)."""

    model_config = ConfigDict(extra="forbid")

    provider: Provider
    configured: bool


class ModelRanks(BaseModel):
    """One model for each strength (spec 038, FR-6); null: the default model stands for it. The
    same one may have several."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fast: ModelId | None = None
    balanced: ModelId | None = None
    strong: ModelId | None = None

    @property
    def ids(self) -> set[str]:
        return {one for one in (self.fast, self.balanced, self.strong) if one is not None}


class OrganizationModels(BaseModel):
    """The whole catalog (retired entries included, catalog order) with the active organization's
    rules, and the state of each provider."""

    models: list[OrganizationModel]
    providers: list[ProviderState]
    default_model_id: str
    ranks: ModelRanks


class OrganizationModelsUpdate(BaseModel):
    """The new rules of the active organization, sent whole (FR-7, FR-10).

    `confidential_model_ids` (spec 004, FR-53, RP8): the models permitted for confidential
    knowledge bases, ALWAYS sent (no default: the body is the authority, the server never adds a
    model there), a subset of `allowed_model_ids`; a model removed from the allowed ones is
    therefore removed from it too. `ranks` (spec 038, FR-6): among them as well; omitted, those of
    now stay."""

    model_config = ConfigDict(extra="forbid")

    allowed_model_ids: list[ModelId] = Field(min_length=1, max_length=MAX_ALLOWED_MODELS)
    default_model_id: ModelId
    confidential_model_ids: list[ModelId] = Field(max_length=MAX_ALLOWED_MODELS)
    ranks: ModelRanks | None = None

    @field_validator("allowed_model_ids", "confidential_model_ids")
    @classmethod
    def _no_duplicates(cls, value: list[str], info: ValidationInfo) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError(f"{info.field_name} must not contain a duplicate")
        return value

    @model_validator(mode="after")
    def _default_is_allowed(self) -> Self:
        if self.default_model_id not in self.allowed_model_ids:
            raise ValueError("default_model_id must be one of allowed_model_ids")
        return self

    @model_validator(mode="after")
    def _confidential_are_allowed(self) -> Self:
        if not set(self.confidential_model_ids) <= set(self.allowed_model_ids):
            raise ValueError("confidential_model_ids must be among allowed_model_ids")
        return self

    @model_validator(mode="after")
    def _ranks_are_allowed(self) -> Self:
        if self.ranks is not None and not self.ranks.ids <= set(self.allowed_model_ids):
            raise ValueError("ranks must be among allowed_model_ids")
        return self


class UsableModels(BaseModel):
    """Models usable for an agent in the active organization (allowed, available, compatible).

    Spec 004 (FR-54, FR-70): for the RAG agent, on the knowledge bases of the request. When one of
    them is confidential (`confidential_scope`), only the models permitted for confidential bases
    are usable; `not_permitted_for_confidential` lists those that would be usable otherwise and are
    left out by that rule alone (catalog order), for the explanation shown to the user. A standard
    scope, and every agent without knowledge bases: false and empty."""

    models: list[CatalogModel]
    default_model_id: str | None  # the organization's default if usable here, else null
    confidential_scope: bool = False
    not_permitted_for_confidential: list[CatalogModel] = Field(default_factory=list)


class ModelRef(BaseModel):
    """The model of a conversation, as shown to its user (FR-21)."""

    id: str
    display_name: str
    provider: Provider
