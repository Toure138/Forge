"""What the routes tell of the models: the view of a catalog entry (`routes/models.py`), and the
models a person may choose in a scope, for an agent (`routes/agents.py`) or for a workflow
(`routes/workflows.py`)."""

from app.agents.registry import AgentSpec
from app.core.config import Settings
from app.core.llm import Catalog, ModelEntry, model_status
from app.schemas.models import CatalogModel, ModelCost, UsableModels
from app.services import model_gateway
from app.services.model_gateway import ModelRules


def catalog_model(entry: ModelEntry, settings: Settings) -> CatalogModel:
    """The contract view of a catalog entry, with its status (computed, no network: FR-4)."""
    cost = entry.cost
    return CatalogModel(
        id=entry.id,
        provider=entry.provider,
        display_name=entry.display_name,
        description=entry.description,
        capabilities=sorted(entry.capabilities),
        context_window=entry.context_window,
        pricing=entry.pricing,
        # The published price; the higher one of a long prompt only serves to count (spec 013).
        cost=None
        if cost is None
        else ModelCost(
            input_usd_per_mtok=cost.input_usd_per_mtok,
            output_usd_per_mtok=cost.output_usd_per_mtok,
        ),
        data_destination=entry.data_destination,
        status=model_status(entry, settings),
    )


def usable_models(
    rules: ModelRules,
    catalog: Catalog,
    settings: Settings,
    spec: AgentSpec,
    *,
    confidential: bool,
    default_model_id: str,
) -> UsableModels:
    """The models usable in a scope; `default_model_id`, the one a run without a choice would use,
    is null when it is not one of them (no other takes its place)."""
    required = spec.required_capabilities
    priced = spec.requires_known_price
    entries = model_gateway.usable_models(
        rules, catalog, settings, required, confidential=confidential, requires_known_price=priced
    )
    left_out = (
        model_gateway.not_permitted_for_confidential(
            rules, catalog, settings, required, requires_known_price=priced
        )
        if confidential
        else []
    )
    usable_ids = {entry.id for entry in entries}
    return UsableModels(
        models=[catalog_model(entry, settings) for entry in entries],
        default_model_id=default_model_id if default_model_id in usable_ids else None,
        confidential_scope=confidential,
        not_permitted_for_confidential=[catalog_model(entry, settings) for entry in left_out],
    )
