"""What starts the regular tasks when their date comes (spec 063, plan « Serveur »; ADR-0048).

One loop for each process of the API, where the Missions live (ADR-0046). `app_claim_regular_task`
gives the identifiers of a task that is due and keeps the other servers away from it for ten
minutes; all the rest is done as its person, under their RLS, with the rights, the bases, the
models and the limits of now. The Mission is then recorded with the plan that was approved, and
started like any other: no page follows it, so its person is told of its end (spec 059).

Before that, and before any call to a model, whatever is not what was agreed to pauses the task. A
limit of spending only passes this date over. When something else is at work, or waits for the
person in the same conversation, the task stays due and is looked at again once the ten minutes are
over. A date missed while no server ran is made up for once: the next one is counted from now.
"""

import asyncio
import logging
from contextlib import suppress
from typing import Final, get_args
from uuid import UUID

from fastapi import FastAPI, Request
from sqlalchemy import text

from app.api import mission_runs
from app.api.following import RunsAtWork
from app.api.routes.agents import approved_mission, pay_mission
from app.auth.people import Principal
from app.auth.users import principal_of
from app.core.authz import OrgContext, context_without_request
from app.core.errors import ApiError
from app.db.context import RequestDb, organization_transaction, request_transaction
from app.schemas.missions import MAX_MISSION_MESSAGE, MissionOffer, TaskModels
from app.schemas.regular_tasks import PauseReason
from app.services import conversations, knowledge_bases, missions, person_runs, regular_tasks
from app.services.analyses import PreparedBy
from app.services.missions import Mission, Preparation
from app.services.model_gateway import RefusalCode
from app.services.regular_tasks import RegularTask

logger = logging.getLogger("forge.agents")

_CLAIM: Final = text("SELECT * FROM app_claim_regular_task(:now)")
_NEEDED: Final = frozenset({"agents:use", "knowledge_bases:use"})
# What a refusal of the usual checks says of the task; any other one: « changed ».
_PAUSES: Final[dict[str, PauseReason]] = {
    "no_readable_knowledge_base": "bases",
    **dict.fromkeys(get_args(RefusalCode), "model"),
}
_PASSES: Final = frozenset({"spending_limit_reached", "organization_suspended"})
_WAITS: Final = frozenset({"run_in_progress"})


class _Paused(Exception):
    def __init__(self, reason: PauseReason) -> None:
        super().__init__(reason)
        self.reason: PauseReason = reason


class RegularRuns:
    def __init__(self, app: FastAPI) -> None:
        self._app, self._state = app, app.state
        # The usual checks read the state of the application from a request: nobody made this one.
        self._request = Request({"type": "http", "app": app, "headers": [], "query_string": b""})
        self._task: asyncio.Task[None] | None = None

    def start(self, every_seconds: float) -> None:
        self._task = asyncio.create_task(self._loop(every_seconds))

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task

    async def _loop(self, every_seconds: float) -> None:
        while True:
            try:
                while await self.run_one():
                    pass
            except Exception as error:  # the next turn tries again; never its text
                logger.error("regular_tasks_error exception=%s", type(error).__name__)
            await asyncio.sleep(every_seconds)

    async def run_one(self) -> bool:
        """Look at one task that is due; whether there was one. A failure leaves it claimed: it is
        looked at again in ten minutes, after the others."""
        now = self._state.clock.now()
        async with request_transaction(self._state.engine) as db:
            due = (await db.connection.execute(_CLAIM, {"now": now})).one_or_none()
            person = None if due is None else await principal_of(db, due.user_id)
        if due is None:
            return False
        if person is not None:
            await self._look_at(person, due.organization_id, due.task_id)
        return True

    async def _look_at(self, person: Principal, organization_id: UUID, task_id: UUID) -> None:
        state = self._state
        try:
            async with organization_transaction(state.engine, person, organization_id) as db:
                await person_runs.lock(db)
                task = await regular_tasks.find(db, task_id, lock=True)
                now = state.clock.now()
                if task is None or task.status != "active" or task.next_at > now:
                    return  # changed since it was claimed
                started = await self._started(db, person, organization_id, task)
        except _Paused as paused:
            await self._settle(person, organization_id, task_id, paused.reason)
        except ApiError as error:
            if error.code not in _WAITS:
                reason = None if error.code in _PASSES else _PAUSES.get(error.code, "changed")
                await self._settle(person, organization_id, task_id, reason)
        else:
            if started is not None:  # once its approval is committed
                at_work: RunsAtWork = state.runs_at_work
                at_work.start(*started)

    async def _started(
        self, db: RequestDb, person: Principal, organization_id: UUID, task: RegularTask
    ) -> tuple[UUID, mission_runs.FollowedRun] | None:
        """The Mission of this date, approved and paid, about to start; None: it waits."""
        state, request, clock = self._state, self._request, self._state.clock
        now = clock.now()
        ctx = await context_without_request(db, person, organization_id)
        if ctx is None:  # the deletion of the organization is asked
            await regular_tasks.skip(db, task, now=now)
            return None
        if not ctx.permissions >= _NEEDED:
            raise _Paused("rights")
        if await regular_tasks.unread(db, task.id) >= regular_tasks.MOST_UNREAD:
            raise _Paused("unread")
        if await person_runs.at_work(db, catalog=state.catalog, now=now) is not None:
            return None
        planned = missions.bases_of(task.plan)
        readable = await knowledge_bases.readable_now(db, ctx, planned)
        if len(readable) != len(planned):
            raise _Paused("bases")
        conversation_id = await self._conversation(db, ctx, task, planned)
        if conversation_id is None:
            return None
        mission = await missions.record(
            db,
            conversation_id,
            Preparation(task.request[:MAX_MISSION_MESSAGE], task.request, regular_task_id=task.id),
            "plan",
            task.plan,
            catalog=state.catalog,
            now=now,
            by=PreparedBy(task.model_id, task.automatic),
        )
        run, offer = await approved_mission(db, ctx, clock, request, mission)
        if (
            regular_tasks.terms_of(readable, run.models) != task.terms
            or regular_tasks.micros_of(offer) > task.max_cost_micros
        ):
            raise _Paused("changed")

        async def offer_now(one: Mission) -> tuple[MissionOffer, TaskModels | None]:
            return offer, missions.models_of(one.plan, run.models)

        mission = await missions.approve(
            db, mission.id, offer.fingerprint, offer_now=offer_now, catalog=state.catalog, now=now
        )
        account = await pay_mission(db, ctx, clock, request, run, mission)
        await conversations.touch(db, conversation_id, now)
        await regular_tasks.started(db, task, conversation_id, now=now)
        return mission.id, mission_runs.followed_run(run, mission, now, account)

    async def _conversation(
        self, db: RequestDb, ctx: OrgContext, task: RegularTask, planned: list[UUID]
    ) -> UUID | None:
        """Its own, or a new one when it is gone; None: something waits for the person there."""
        now = self._state.clock.now()
        found = await regular_tasks.conversation_of(
            db,
            ctx,
            task,
            now=now,
            retention_days=self._state.settings.conversation_retention_days,
        )
        if found is None:
            return await conversations.create(
                db,
                missions.AGENT_NAME,
                task.model_id,
                now,
                knowledge_base_ids=planned,
                question=task.request,
                automatic=task.automatic,
            )
        return None if await regular_tasks.something_waits(db, found, now=now) else found

    async def _settle(
        self, person: Principal, organization_id: UUID, task_id: UUID, reason: PauseReason | None
    ) -> None:
        """In another transaction: the first one is undone. `reason`: None, this date only."""
        now = self._state.clock.now()
        async with organization_transaction(self._state.engine, person, organization_id) as db:
            task = await regular_tasks.find(db, task_id, lock=True)
            if task is None or task.status != "active":
                return
            if reason is None:
                await regular_tasks.skip(db, task, now=now)
            else:
                await regular_tasks.pause(db, task_id, reason, now=now)
