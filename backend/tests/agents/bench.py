"""What the parts of the Analyst need, called alone (spec 012, phase 3): the access of a person, an
analysis they approved, and a meter. The person is Carole, in Acme, unless told otherwise."""

import dataclasses
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from sqlalchemy.ext.asyncio import AsyncEngine

from app.agents.blocks.limits import OUTPUT_TOKENS, ApprovedAnalysis, Limits, Meter
from app.core.llm import ModelEntry, bounded
from app.services.analyses import Analysis, PlannedReading
from app.services.document_access import DocumentAccess
from tests.conftest import settings_for_tests
from tests.factories import IndexedDocument, KnowledgeBase, Person, World
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.models import FakeModels
from tests.services.test_analyses import Desk, running_analysis
from tests.services.test_document_access import access_of
from tests.services.test_drive_access import principal_of

GEMINI = TEST_CATALOG.require("google_genai:gemini-test")
CLAUDE = TEST_CATALOG.require("anthropic:claude-opus-5-5")

# How the installed Google client reports an output stopped by its maximum.
MAX_TOKENS = {"finish_reason": "MAX_TOKENS", "normalized_finish_reason": "length"}


async def permitted() -> bool:
    return True


async def forbidden() -> bool:
    return False


class Bench:
    def __init__(self, world: World, engine: AsyncEngine) -> None:
        self.world, self.engine = world, engine
        self.desk = Desk(world, engine)
        self.pauses: list[float] = []  # those of the meters, which never really wait

    def access(self, *bases: KnowledgeBase, person: Person | None = None) -> DocumentAccess:
        world = self.world
        return access_of(world, self.engine, person or world.carole, bases or [world.contrats])

    async def pause(self, seconds: float) -> None:
        assert self.engine.sync_engine.pool.checkedout() == 0  # type: ignore[attr-defined]
        self.pauses.append(seconds)

    async def approved(self) -> ApprovedAnalysis:
        return self.approval(await running_analysis(self.desk))

    def approval(
        self,
        analysis: Analysis,
        person: Person | None = None,
        org: UUID | None = None,
        at: datetime | None = None,
    ) -> ApprovedAnalysis:
        world = self.world
        return ApprovedAnalysis(
            self.engine,
            principal_of(person or world.carole),
            org or world.acme,
            analysis.id,
            at or world.now,
        )

    def meter(
        self,
        analysis: ApprovedAnalysis | None,
        *,
        entry: ModelEntry = GEMINI,
        still_permitted: Any = permitted,
        spent_micros: int = 0,
        searches_used: int = 0,
        sleep: Any = None,
        **limits: Any,
    ) -> Meter:
        return Meter(
            entry,
            dataclasses.replace(Limits.from_settings(settings_for_tests()), **limits),
            still_permitted=still_permitted,
            analysis=analysis,
            clock=self.world.clock,
            spent_micros=spent_micros,
            searches_used=searches_used,
            sleep=sleep or self.pause,
        )

    def leave(self, kb: KnowledgeBase, person: Person | None = None) -> None:
        """The person loses `kb`."""
        self.world.execute(
            kb.organization_id,
            "DELETE FROM knowledge_base_members"
            " WHERE organization_id = %s AND knowledge_base_id = %s AND user_id = %s",
            kb.organization_id,
            kb.id,
            (person or self.world.carole).id,
        )


def model_of(models: FakeModels, entry: ModelEntry = GEMINI) -> BaseChatModel:
    """The fake model of `entry`, built as the registry does for the Analyst."""
    return models(bounded(entry, OUTPUT_TOKENS))


def planned(document: IndexedDocument, characters: int, total: int | None = None) -> PlannedReading:
    return PlannedReading(document.id, document.knowledge_base.id, characters, total or characters)


def sent(messages: Sequence[BaseMessage]) -> str:
    """Everything the model was given in one call."""
    return "\n".join(str(message.content) for message in messages)


PASSAGE_ID = re.compile(r'<passage id="([0-9a-f]{8})"')


def noted(messages: Sequence[BaseMessage]) -> str:
    """The notes of a careful model: one line per passage it was given."""
    return "\n".join(
        f"Préavis : trois mois [{found}]" for found in PASSAGE_ID.findall(sent(messages))
    )
