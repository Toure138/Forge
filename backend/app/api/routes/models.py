"""Model rules of the active organization (`X-Organization-Id`), spec 003.

GET /organization/models  -> the whole catalog with each model's status and the organization's
                             rules (permitted for confidential bases included, spec 004), and the
                             state of each provider (`models:read`)
PUT /organization/models  -> replace the rules: allow, remove, set the default, permit for
                             confidential bases; audited with the rules before and after
                             (`models:manage`)

No route creates, changes or retires an entry of the catalog (FR-3, AC-3): it is versioned code
(`app/core/llm/catalog.py`). The rules of another organization are never addressable: the
organization comes from the header, checked against the user's membership by `require` (404
`organization_not_found` otherwise, the same answer as for an organization that does not exist).
"""

from typing import Annotated, get_args

from fastapi import APIRouter

from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.core.authz import OrgContext, require
from app.core.config import Settings
from app.core.llm import Catalog, ModelEntry, model_status
from app.core.llm.catalog import Provider, provider_configured
from app.db.context import RequestDbDep
from app.schemas.models import (
    CatalogModel,
    ModelCost,
    OrganizationModel,
    OrganizationModels,
    OrganizationModelsUpdate,
    ProviderState,
)
from app.services import model_gateway
from app.services.model_gateway import ModelRules

router = APIRouter(tags=["models"])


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


def organization_models(
    rules: ModelRules, catalog: Catalog, settings: Settings
) -> OrganizationModels:
    """The whole catalog (retired entries included, catalog order) with the organization's rules,
    and whether each provider is configured: never any part of a key (FR-27, AC-31)."""
    allowed = set(rules.allowed_model_ids)
    confidential = set(rules.confidential_model_ids)
    return OrganizationModels(
        models=[
            OrganizationModel(
                **catalog_model(entry, settings).model_dump(),
                allowed=entry.id in allowed,
                is_default=entry.id == rules.default_model_id,
                confidential=entry.id in confidential,
            )
            for entry in catalog.entries
        ],
        providers=[
            ProviderState(provider=provider, configured=provider_configured(provider, settings))
            for provider in get_args(Provider)
        ],
        default_model_id=rules.default_model_id,
    )


@router.get(
    "/organization/models", name="get_organization_models", response_model=OrganizationModels
)
async def get_organization_models(
    _: Annotated[OrgContext, require("models:read")],
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
) -> OrganizationModels:
    rules = await model_gateway.read_rules(db)
    return organization_models(rules, catalog, settings)


@router.put(
    "/organization/models", name="update_organization_models", response_model=OrganizationModels
)
async def update_organization_models(
    body: OrganizationModelsUpdate,
    _: Annotated[OrgContext, require("models:manage")],
    db: RequestDbDep,
    catalog: CatalogDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> OrganizationModels:
    """FR-7, FR-10, FR-11: 409 `model_not_available` when a model added (or a new default) is not
    available; the change applies from the next request of every member (FR-12). Spec 004
    (FR-53, RP8): the models permitted for confidential bases are those of the body, nothing
    more (422 unless they are allowed)."""
    rules = await model_gateway.update_rules(
        db,
        allowed=body.allowed_model_ids,
        default=body.default_model_id,
        confidential=body.confidential_model_ids,
        catalog=catalog,
        settings=settings,
        now=clock.now(),
    )
    return organization_models(rules, catalog, settings)
