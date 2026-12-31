"""The databases of an organization (spec 052, plan P1 to P3; ADR-0041).

An administrator connects one and opens tables of it; a person reads what is open to them. The
rights are read again at each call, then once more in the transaction that attaches the result. No
connection to the database of Forge is held while another database answers. Each change checks the
administrator again and locks the row.
"""

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import anyio
from sqlalchemy import ColumnElement, and_, delete, exists, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncEngine

from app.calculation.values import written
from app.calculation.workbook import WorkbookRefused
from app.core.authz import OrgContext, permission_denied, permissions_now
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.data_sources import catalog, sheet
from app.data_sources.client import DataReader, Rows, Target
from app.data_sources.errors import DataSourceError
from app.data_sources.network import allowed
from app.data_sources.query import Opened, asked
from app.db import tables
from app.db.context import RequestDb, organization_transaction
from app.schemas.audit import AuditAction, AuditDetailValue
from app.schemas.data_sources import (
    DataAudience,
    DataChoice,
    DataConnection,
    DataFilter,
    DataOrigin,
    DataPreview,
    DataRequest,
    DataSourceAdmin,
    DataSourceInput,
    DataSourceLevel,
    DataSources,
    DataSourcesAdmin,
    DataSourceUpdate,
    DataSourceView,
    DataTable,
    DataTableAdmin,
    FoundTables,
    OpenedTables,
)
from app.services import audit
from app.tool_servers.secrets import DatabasePasswordCipher, UndecryptableSecret

logger = logging.getLogger("forge.data_sources")
MAX_SOURCES: Final = 10
MAX_ROWS: Final = 20_000
SHOWN_ROWS: Final = 20
KINDS: Final = {"postgresql": "PostgreSQL", "supabase": "Supabase"}
_TESTS: Final = {
    "equal": "est",
    "different": "n'est pas",
    "contains": "contient",
    "at_least": "à partir de",
    "at_most": "jusqu'à",
    "empty": "est vide",
}

S = tables.data_sources
T = tables.data_source_tables
P = tables.data_source_people


def not_found() -> ApiError:
    """Unknown, not open to this person, or of another organization: one answer (AC-5, AC-6)."""
    return ApiError(404, "data_source_not_found", "Data source or table not found.")


@contextmanager
def refusals() -> Iterator[None]:
    """A closed error for each failure; only its kind is written to the log (AC-14)."""
    try:
        yield
    except DataSourceError as error:
        logger.warning("data_source_failed kind=%s", error.kind)
        raise _refusal(error) from None


def _refusal(error: DataSourceError) -> ApiError:
    match error.kind:
        case "refused":
            return ApiError(502, "data_source_refused", "The database refused this connection.")
        case "certificate":
            return ApiError(502, "data_certificate_refused", "The certificate is not accepted.")
        case "timeout":
            return ApiError(504, "data_source_timeout", "The database took too long.")
        case "can_write":
            return ApiError(422, "data_role_can_write", "This database role can write.")
        case "privileged":
            return ApiError(422, "data_role_privileged", "This database role is privileged.")
        case "changed":
            return ApiError(409, "data_table_changed", "This table is no longer what it was.")
        case "too_many":
            return too_many_rows()
        case "invalid":
            return ApiError(422, "data_request_invalid", "This request does not fit the table.")
        case "unreachable":
            return ApiError(502, "data_source_unreachable", "The database does not answer.")


def too_many_rows() -> ApiError:
    return ApiError(413, "data_too_many_rows", "Too many rows: filter or summarize.")


@dataclass(frozen=True)
class Usable:
    """A table open to a person now, and how to read it."""

    source_id: UUID
    name: str
    level: DataSourceLevel
    label: str
    target: Target
    opened: Opened


@dataclass(frozen=True)
class Taken:
    """What a person took, ready to be attached."""

    file_name: str
    content: bytes = field(repr=False)
    level: DataSourceLevel
    origin: DataOrigin


class DataSourceService:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        clock: Clock,
        *,
        cipher: DatabasePasswordCipher | None,
        reader: DataReader,
    ) -> None:
        self.engine = engine
        self.settings = settings
        self.clock = clock
        self.cipher = cipher
        self.reader = reader

    @property
    def available(self) -> bool:
        return self.cipher is not None and self.settings.data_sources_available()

    def _cipher(self) -> DatabasePasswordCipher:
        if self.cipher is None or not self.available:
            raise ApiError(409, "data_sources_unavailable", "Databases are not available.")
        return self.cipher

    # --- for a person ---

    async def list_mine(self, db: RequestDb, ctx: OrgContext) -> DataSources:
        """Those with something open to this person, whose address is still allowed."""
        if not self.available:
            return DataSources(sources=[])
        rows = (
            await db.connection.execute(
                select(S.c.id, S.c.name, S.c.kind, S.c.level, S.c.host, S.c.port)
                .where(_open_to(ctx))
                .order_by(func.lower(S.c.name), S.c.id)
            )
        ).all()
        kept = [row for row in rows if allowed(row.host, row.port, self.settings)]
        opened = await _tables(db, [row.id for row in kept])
        return DataSources(
            sources=[
                DataSourceView(
                    id=row.id,
                    name=row.name,
                    kind=row.kind,
                    level=row.level,
                    tables=[
                        DataTable(id=one["id"], label=one["label"], columns=one["columns"])
                        for one in opened[row.id]
                    ],
                )
                for row in kept
                if row.id in opened
            ]
        )

    async def usable(
        self, db: RequestDb, ctx: OrgContext, source_id: UUID, table_id: UUID
    ) -> Usable:
        cipher = self._cipher()
        statement = (
            select(S, T.c.schema_name, T.c.name.label("table_name"), T.c.label, T.c.columns)
            .select_from(
                S.join(T, and_(T.c.organization_id == S.c.organization_id, T.c.source_id == S.c.id))
            )
            .where(_open_to(ctx), S.c.id == source_id, T.c.id == table_id)
        )
        row = (await db.connection.execute(statement)).mappings().one_or_none()
        if row is None:
            raise not_found()
        return Usable(
            source_id=source_id,
            name=row["name"],
            level=row["level"],
            label=row["label"],
            target=_target(row, cipher),
            opened=Opened(
                row["schema_name"],
                row["table_name"],
                {one["name"]: one["kind"] for one in row["columns"]},
            ),
        )

    async def preview(
        self, db: RequestDb, ctx: OrgContext, source_id: UUID, request: DataRequest
    ) -> DataPreview:
        chosen = await self.usable(db, ctx, source_id, request.table_id)
        with refusals():
            query = asked(chosen.opened, request)
            await db.release()
            async with self._reading(ctx, chosen, request) as reading:
                total = await reading.count(query, MAX_ROWS)
                found = await reading.rows(query, SHOWN_ROWS)
        return DataPreview(
            columns=list(found.headers),
            rows=[[_shown(value) for value in row] for row in found.rows],
            total_rows=total if total <= MAX_ROWS else None,
            max_rows=MAX_ROWS,
        )

    async def take(self, ctx: OrgContext, chosen: Usable, choice: DataChoice) -> Taken:
        """Every row, or none (FR-12)."""
        with refusals():
            query = asked(chosen.opened, choice)
            async with self._reading(ctx, chosen, choice) as reading:
                found = await reading.rows(query, MAX_ROWS + 1)
            if len(found.rows) > MAX_ROWS:
                raise DataSourceError("too_many")
        if not found.rows:
            raise ApiError(422, "data_no_rows", "Nothing matches this request.")
        now = self.clock.now()
        origin = DataOrigin(
            kind=chosen.target.kind,
            source_id=chosen.source_id,
            name=chosen.name,
            table=chosen.label,
            request=DataRequest.model_validate(choice.model_dump(exclude={"source_id"})),
            rows=len(found.rows),
            taken_at=now,
        )
        content = await anyio.to_thread.run_sync(_written, chosen, found, origin)
        return Taken(_file_name(origin), content, chosen.level, origin)

    def _reading(self, ctx: OrgContext, chosen: Usable, request: DataRequest) -> Any:
        return self.reader.reading(
            chosen.target, email=ctx.principal.email_normalized, timezone=request.timezone
        )

    async def attaching(self, db: RequestDb, ctx: OrgContext, taken: Taken) -> None:
        """In the transaction that attaches `taken`: the rights once more, then the journal."""
        request = taken.origin.request
        now = await self.usable(db, ctx, taken.origin.source_id, request.table_id)
        if now.level != taken.level:
            raise ApiError(409, "data_table_changed", "This table is no longer what it was.")
        await _record(
            db,
            "data_source.taken",
            now.source_id,
            self.clock.now(),
            {
                "table_id": str(request.table_id),
                "rows": taken.origin.rows,
                "summary": request.summary is not None,
            },
        )

    # --- administration ---

    async def list_admin(self, db: RequestDb) -> DataSourcesAdmin:
        statement = select(S).where(S.c.organization_id == _org(db))
        rows = (
            await db.connection.execute(statement.order_by(func.lower(S.c.name), S.c.id))
        ).mappings()
        return DataSourcesAdmin(
            available=self.available,
            hosts=[*self.settings.data_source_hosts, *self.settings.data_source_private_hosts],
            max_sources=MAX_SOURCES,
            sources=[await self._view(db, row) for row in rows.all()],
        )

    async def create(
        self, db: RequestDb, ctx: OrgContext, given: DataSourceInput
    ) -> DataSourceAdmin:
        """FR-2: a real connection first; nothing is kept of one that fails."""
        cipher = self._cipher()
        await _check_room(db)
        await db.release()
        await self._tried(ctx, given.connection)
        async with organization_transaction(self.engine, ctx.principal, ctx.organization_id) as tx:
            await _still_manages(tx, ctx)
            await _check_room(tx, lock=True)
            source_id, now = uuid4(), self.clock.now()
            await tx.connection.execute(
                insert(S).values(
                    id=source_id,
                    organization_id=_org(tx),
                    name=given.name,
                    level=given.level,
                    audience=given.audience,
                    created_at=now,
                    updated_at=now,
                    **_connection_values(cipher, tx, source_id, given.connection),
                )
            )
            await _set_people(tx, source_id, given.audience, given.people)
            await _record(
                tx,
                "data_source.created",
                source_id,
                now,
                {"kind": given.connection.kind, "level": given.level, "audience": given.audience},
            )
            return await self._view(tx, await _row(tx, source_id))

    async def update(
        self, db: RequestDb, ctx: OrgContext, source_id: UUID, given: DataSourceUpdate
    ) -> DataSourceAdmin:
        await _still_manages(db, ctx)
        before = await _row(db, source_id, lock=True)
        now = self.clock.now()
        await db.connection.execute(
            update(S)
            .where(S.c.organization_id == _org(db), S.c.id == source_id)
            .values(name=given.name, level=given.level, audience=given.audience, updated_at=now)
        )
        await _set_people(db, source_id, given.audience, given.people)
        await _record(
            db,
            "data_source.updated",
            source_id,
            now,
            {
                "renamed": before["name"] != given.name,
                "level": given.level,
                "audience": given.audience,
                "people": len(given.people),
            },
        )
        return await self._view(db, await _row(db, source_id))

    async def connect(
        self, db: RequestDb, ctx: OrgContext, source_id: UUID, given: DataConnection
    ) -> DataSourceAdmin:
        """FR-5: the address and the password together. Another database closes every table: the
        same name may hold something else there."""
        cipher = self._cipher()
        await _row(db, source_id)
        await db.release()
        await self._tried(ctx, given)
        async with organization_transaction(self.engine, ctx.principal, ctx.organization_id) as tx:
            await _still_manages(tx, ctx)
            before = await _row(tx, source_id, lock=True)
            now = self.clock.now()
            same = all(
                before[name] == getattr(given, name) for name in ("host", "port", "database")
            )
            await tx.connection.execute(
                update(S)
                .where(S.c.organization_id == _org(tx), S.c.id == source_id)
                .values(updated_at=now, **_connection_values(cipher, tx, source_id, given))
            )
            if not same:
                await tx.connection.execute(
                    delete(T).where(T.c.organization_id == _org(tx), T.c.source_id == source_id)
                )
            await _record(
                tx, "data_source.reconnected", source_id, now, {"other_database": not same}
            )
            return await self._view(tx, await _row(tx, source_id))

    async def delete(self, db: RequestDb, ctx: OrgContext, source_id: UUID) -> None:
        await _still_manages(db, ctx)
        await _row(db, source_id, lock=True)
        await db.connection.execute(
            delete(S).where(S.c.organization_id == _org(db), S.c.id == source_id)
        )
        await _record(db, "data_source.deleted", source_id, self.clock.now(), {})

    async def found(self, db: RequestDb, ctx: OrgContext, source_id: UUID) -> FoundTables:
        """What the role of the connection may read now."""
        target = _target(await _row(db, source_id), self._cipher())
        await db.release()
        with refusals():
            async with self.reader.reading(target, email=ctx.principal.email_normalized) as reading:
                return await catalog.readable(reading)

    async def open_tables(
        self, db: RequestDb, ctx: OrgContext, source_id: UUID, given: OpenedTables
    ) -> DataSourceAdmin:
        """Only what the database itself says is readable; the kinds are its own."""
        there = {
            (one.schema_name, one.name): {column.name: column.kind for column in one.columns}
            for one in (await self.found(db, ctx, source_id)).tables
        }
        rows = []
        for one in given.tables:
            columns = there.get((one.schema_name, one.name), {})
            if len(set(one.columns)) != len(one.columns) or not set(one.columns) <= set(columns):
                raise ApiError(409, "data_table_changed", "This table is no longer what it was.")
            rows.append(
                {
                    "schema_name": one.schema_name,
                    "name": one.name,
                    "label": one.label,
                    "columns": [{"name": name, "kind": columns[name]} for name in one.columns],
                }
            )
        named = {(row["schema_name"], row["name"]) for row in rows}
        if len(named) != len(rows):
            raise ApiError(422, "data_request_invalid", "A table is there twice.")
        async with organization_transaction(self.engine, ctx.principal, ctx.organization_id) as tx:
            await _still_manages(tx, ctx)
            await _row(tx, source_id, lock=True)
            before = {
                (one["schema_name"], one["name"]): one["id"]
                for one in (await _tables(tx, [source_id])).get(source_id, [])
            }
            gone = [before[key] for key in before.keys() - named]
            if gone:
                await tx.connection.execute(
                    delete(T).where(T.c.organization_id == _org(tx), T.c.id.in_(gone))
                )
            for row in rows:
                kept = before.get((row["schema_name"], row["name"]))
                statement: Any
                if kept is None:
                    statement = insert(T).values(
                        id=uuid4(), organization_id=_org(tx), source_id=source_id, **row
                    )
                else:
                    statement = (
                        update(T)
                        .where(T.c.organization_id == _org(tx), T.c.id == kept)
                        .values(label=row["label"], columns=row["columns"])
                    )
                await tx.connection.execute(statement)
            await _record(
                tx,
                "data_source.tables_changed",
                source_id,
                self.clock.now(),
                {"opened": len(named - before.keys()), "closed": len(gone), "tables": len(rows)},
            )
            return await self._view(tx, await _row(tx, source_id))

    async def _tried(self, ctx: OrgContext, given: DataConnection) -> None:
        target = Target(
            kind=given.kind,
            host=given.host,
            port=given.port,
            database=given.database,
            username=given.username,
            password=given.password,
            certificate=given.certificate or None,
        )
        with refusals():
            async with self.reader.reading(target, email=ctx.principal.email_normalized):
                pass

    async def _view(self, db: RequestDb, row: RowMapping) -> DataSourceAdmin:
        people = await db.connection.execute(
            select(P.c.user_id)
            .where(P.c.organization_id == _org(db), P.c.source_id == row["id"])
            .order_by(P.c.user_id)
        )
        opened = (await _tables(db, [row["id"]])).get(row["id"], [])
        return DataSourceAdmin(
            id=row["id"],
            name=row["name"],
            kind=row["kind"],
            host=row["host"],
            port=row["port"],
            database=row["database"],
            username=row["username"],
            level=row["level"],
            audience=row["audience"],
            people=list(people.scalars()),
            host_allowed=allowed(row["host"], row["port"], self.settings),
            has_certificate=row["certificate"] is not None,
            tables=[DataTableAdmin.model_validate(dict(one)) for one in opened],
        )


# --- rows ---


def _org(db: RequestDb) -> UUID:
    if db.organization_id is None:
        raise RuntimeError("the databases need the active organization (set_organization)")
    return db.organization_id


def _open_to(ctx: OrgContext) -> ColumnElement[bool]:
    """FR-7, for the permissions of `ctx`, read in the same request."""
    who: list[ColumnElement[bool]] = [
        and_(
            S.c.audience == "chosen",
            exists(
                select(P.c.user_id).where(
                    P.c.organization_id == S.c.organization_id,
                    P.c.source_id == S.c.id,
                    P.c.user_id == ctx.principal.user_id,
                )
            ),
        ),
        S.c.audience == "members",
    ]
    if "data_sources:manage" in ctx.permissions:
        who.append(S.c.audience == "admins")
    return and_(S.c.organization_id == ctx.organization_id, or_(*who))


async def _row(db: RequestDb, source_id: UUID, *, lock: bool = False) -> RowMapping:
    statement = select(S).where(S.c.organization_id == _org(db), S.c.id == source_id)
    if lock:
        statement = statement.with_for_update()
    row = (await db.connection.execute(statement)).mappings().one_or_none()
    if row is None:
        raise not_found()
    return row


async def _tables(db: RequestDb, source_ids: Sequence[UUID]) -> dict[UUID, list[RowMapping]]:
    found: dict[UUID, list[RowMapping]] = {}
    if source_ids:
        statement = (
            select(T)
            .where(T.c.organization_id == _org(db), T.c.source_id.in_(source_ids))
            .order_by(func.lower(T.c.label), T.c.id)
        )
        for row in (await db.connection.execute(statement)).mappings():
            found.setdefault(row["source_id"], []).append(row)
    return found


async def _check_room(db: RequestDb, *, lock: bool = False) -> None:
    if lock:
        o = tables.organizations
        await db.connection.execute(
            select(o.c.id).where(o.c.id == _org(db)).with_for_update(key_share=True)
        )
    count = await db.connection.scalar(
        select(func.count()).select_from(S).where(S.c.organization_id == _org(db))
    )
    if int(count or 0) >= MAX_SOURCES:
        raise ApiError(409, "data_source_limit_reached", "Too many databases.")


async def _still_manages(db: RequestDb, ctx: OrgContext) -> None:
    held = await permissions_now(db, ctx.organization_id, ctx.principal.user_id)
    if "data_sources:manage" not in held:
        raise permission_denied()


async def _set_people(
    db: RequestDb, source_id: UUID, audience: DataAudience, people: Sequence[UUID]
) -> None:
    """Members of the organization only: another identifier is told as unknown, not why."""
    await db.connection.execute(
        delete(P).where(P.c.organization_id == _org(db), P.c.source_id == source_id)
    )
    wanted = set(people) if audience == "chosen" else set()
    if not wanted:
        return
    m = tables.memberships
    there = set(
        (
            await db.connection.execute(
                select(m.c.user_id).where(m.c.organization_id == _org(db), m.c.user_id.in_(wanted))
            )
        ).scalars()
    )
    if there != wanted:
        raise ApiError(404, "member_not_found", "Member not found.")
    await db.connection.execute(
        insert(P),
        [
            {"organization_id": _org(db), "source_id": source_id, "user_id": user_id}
            for user_id in sorted(there)
        ],
    )


def _connection_values(
    cipher: DatabasePasswordCipher, db: RequestDb, source_id: UUID, given: DataConnection
) -> dict[str, Any]:
    return {
        "kind": given.kind,
        "host": given.host,
        "port": given.port,
        "database": given.database,
        "username": given.username,
        "password_ciphertext": cipher.encrypt(_org(db), source_id, given.password),
        "certificate": given.certificate or None,
    }


def _target(row: RowMapping, cipher: DatabasePasswordCipher) -> Target:
    try:
        password = cipher.decrypt(row["organization_id"], row["id"], row["password_ciphertext"])
    except UndecryptableSecret:
        raise _refusal(DataSourceError("refused")) from None
    return Target(
        kind=row["kind"],
        host=row["host"],
        port=row["port"],
        database=row["database"],
        username=row["username"],
        password=password,
        certificate=row["certificate"],
    )


async def _record(
    db: RequestDb,
    action: AuditAction,
    source_id: UUID,
    now: datetime,
    details: dict[str, AuditDetailValue],
) -> None:
    """FR-18: identifiers, numbers and closed words."""
    await audit.record(
        db,
        action=action,
        outcome="success",
        now=now,
        target_type="data_source",
        target_id=str(source_id),
        details=details,
    )


# --- the file ---


def _shown(value: Any) -> str:
    return written(sheet.cell_of(value))[:500]


def _written(chosen: Usable, found: Rows, origin: DataOrigin) -> bytes:
    try:
        return sheet.file_of(chosen.label, found, explained(origin), now=origin.taken_at)
    except WorkbookRefused:
        raise too_many_rows() from None


def explained(origin: DataOrigin) -> list[str]:
    """What the last sheet of the file says of it (FR-13)."""
    zone = origin.request.timezone
    at = origin.taken_at.astimezone(ZoneInfo(zone))
    return [
        f"Base de données : {origin.name} ({KINDS[origin.kind]})",
        f"Table : {origin.table}",
        *(f"Filtre : {_filtered(one)}" for one in origin.request.filters),
        f"Lignes : {origin.rows}",
        f"Lu le {at:%d/%m/%Y} à {at:%H:%M} ({zone})",
    ]


def _filtered(one: DataFilter) -> str:
    return " ".join([one.column, _TESTS[one.test], ", ".join(one.values)]).strip()


def _file_name(origin: DataOrigin) -> str:
    """A label is what an administrator typed: only its letters, digits and simple signs stay."""
    at = origin.taken_at.astimezone(ZoneInfo(origin.request.timezone))
    label = "".join(c if c.isalnum() or c in " -_'" else " " for c in origin.table)
    label = " ".join(label.split()) or "Données"
    summary = " - résumé" if origin.request.summary is not None else ""
    return f"{label}{summary} {at:%Y-%m-%d %Hh%M}.xlsx"
