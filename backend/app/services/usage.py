"""The totals of the month, by mode and by models, from the audit log of the active organization
(spec 038, FR-15; `audit.model_uses`)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Final, get_args

from app.core.llm import Catalog
from app.db.context import RequestDb
from app.schemas.choices import Mode
from app.schemas.usage import ModelsUse, ModeUse, OrganizationUsage, UsageMode
from app.services import audit
from app.services.model_gateway import AUDIT_ID_SEPARATOR
from app.services.spending import SPENDING_ZONE, spending_month, to_dollars

_MODES: Final[Mapping[str, UsageMode]] = {
    "assistant": "direct",
    "rag": "question",
    "analyst": "analysis",
    "mission": "mission",
    "choice": "choice",
    "photo": "photo",
    "guide": "guide",
}
_ORDER: Final[tuple[UsageMode, ...]] = (*get_args(Mode), "configured", "choice", "photo", "guide")


@dataclass
class _Total:
    runs: int = 0
    automatic: int = 0
    micros: int = 0

    def add(self, row: audit.ModelUse) -> None:
        self.runs += row.runs
        self.automatic += row.automatic
        self.micros += row.micros


@dataclass
class _Totals:
    by_mode: dict[UsageMode, _Total] = field(default_factory=dict)
    by_models: dict[tuple[str, ...], _Total] = field(default_factory=dict)


async def of_month(db: RequestDb, catalog: Catalog, now: datetime) -> OrganizationUsage:
    month = spending_month(now)
    known = [name for name in _MODES if name != "choice"]
    since = datetime.combine(month, time(), SPENDING_ZONE)
    totals = _Totals()
    for row in await audit.model_uses(db, since=since, agents=known):
        ids = tuple(sorted(row.models.split(AUDIT_ID_SEPARATOR)))
        totals.by_mode.setdefault(_MODES.get(row.target, "configured"), _Total()).add(row)
        totals.by_models.setdefault(ids, _Total()).add(row)
    return OrganizationUsage(
        month=month,
        by_mode=[
            ModeUse(
                mode=mode,
                runs=total.runs,
                automatic=total.automatic,
                cost_usd=to_dollars(total.micros),
            )
            for mode in _ORDER
            if (total := totals.by_mode.get(mode)) is not None
        ],
        by_models=[
            ModelsUse(
                models=[_name(catalog, one) for one in ids],
                runs=total.runs,
                cost_usd=to_dollars(total.micros),
            )
            for ids, total in sorted(
                totals.by_models.items(), key=lambda one: (-one[1].micros, one[0])
            )
        ],
    )


def _name(catalog: Catalog, model_id: str) -> str:
    entry = catalog.get(model_id)
    return model_id if entry is None else entry.display_name
