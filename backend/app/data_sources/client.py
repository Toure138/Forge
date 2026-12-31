"""One reading of a database of an organization (spec 052, FR-3, FR-15, FR-17).

A connection is opened for one reading and closed after it: nothing is kept between two people.
Its transaction is READ ONLY and sees one instant. The role is checked again each time: it must be
unable to write, whatever Forge does. Nothing of an error of the database goes further than its
closed kind.
"""

import asyncio
import json
import logging
import tempfile
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import anyio
import certifi
import psycopg
from psycopg import errors, sql
from pydantic import SecretStr

from app.core.config import Settings
from app.data_sources.errors import DataSourceError
from app.data_sources.network import Place, Resolver, place_of, resolve
from app.data_sources.query import Query, counted
from app.schemas.data_sources import DataSourceKind

# At DEBUG, psycopg writes the address and the role of each connection.
logging.getLogger("psycopg").setLevel(logging.INFO)

AT_ONCE: Final = 4
CONNECT_SECONDS: Final = 5
STATEMENT_MILLISECONDS: Final = 10_000
READING_SECONDS: Final = 30
MAX_CHARACTERS: Final = 20_000_000
_BATCH: Final = 100
_BATCH_CHARACTERS: Final = 2_000_000

# Setting a name to a role makes it a member; whoever may become a privileged role is one.
_PRIVILEGED: Final = """
    SELECT EXISTS (
        SELECT FROM pg_roles AS r
         WHERE pg_has_role(current_user, r.oid, 'MEMBER')
           AND (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb
                OR r.rolreplication
                OR r.rolname IN ('pg_write_all_data', 'pg_execute_server_program',
                                 'pg_read_server_files', 'pg_write_server_files',
                                 'pg_signal_backend', 'pg_maintain', 'pg_database_owner')))
"""
_CAN_WRITE: Final = """
    SELECT EXISTS (
        SELECT FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
         WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
           AND n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND n.nspname !~ '^pg_(toast|temp)'
           AND (has_table_privilege(c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')
                OR has_any_column_privilege(c.oid, 'INSERT, UPDATE')))
"""


@dataclass(frozen=True)
class Target:
    """How to reach one database. `repr` shows neither the password nor the address."""

    kind: DataSourceKind
    host: str = field(repr=False)
    port: int = field(repr=False)
    database: str = field(repr=False)
    username: str = field(repr=False)
    password: SecretStr = field(repr=False)
    certificate: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Rows:
    headers: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...] = field(repr=False)


class Reading:
    """What may be asked during one reading."""

    def __init__(self, connection: psycopg.AsyncConnection[tuple[Any, ...]]) -> None:
        self._connection = connection

    async def every(self, statement: str) -> list[tuple[Any, ...]]:
        """A statement of Forge itself, about the catalog."""
        with _closed():
            return await (await self._connection.execute(sql.SQL(statement))).fetchall()  # type: ignore[arg-type]

    async def count(self, query: Query, most: int) -> int:
        """Up to `most` + 1."""
        with _closed():
            found = await (await self._connection.execute(*counted(query, most))).fetchone()
        return int(found[0]) if found is not None else 0

    async def rows(self, query: Query, most: int) -> Rows:
        """The first `most` rows, by small lots: a row may be large."""
        found: list[tuple[Any, ...]] = []
        characters, lot = 0, _BATCH
        with _closed():
            async with self._connection.cursor(name="forge_reading") as cursor:
                await cursor.execute(query.statement, query.values)
                while len(found) < most:
                    batch = await cursor.fetchmany(min(lot, most - len(found)))
                    if not batch:
                        break
                    found += batch
                    size = sum(len(cell) for row in batch for cell in row if isinstance(cell, str))
                    characters += size
                    if characters > MAX_CHARACTERS:
                        raise DataSourceError("too_many")
                    lot = max(1, min(2_000, _BATCH_CHARACTERS * len(batch) // max(size, 1_000)))
        return _without_blanks(query, found)


def _without_blanks(query: Query, rows: Sequence[tuple[Any, ...]]) -> Rows:
    """A count of rows without a value is told only when there are some."""
    kept = [
        place
        for place in range(len(query.headers))
        if place not in query.blanks or any(row[place] for row in rows)
    ]
    return Rows(
        tuple(query.headers[place] for place in kept),
        tuple(tuple(row[place] for place in kept) for row in rows),
    )


@contextmanager
def _closed() -> Iterator[None]:
    try:
        yield
    except (errors.QueryCanceled, errors.LockNotAvailable):
        raise DataSourceError("timeout") from None
    except psycopg.DataError:
        raise DataSourceError("invalid") from None
    except psycopg.Error as error:
        # The connection (08), its resources (53) or an operator (57) stopped it; any other code is
        # about the table: another type, a view that tries to write…
        lost = error.sqlstate is None or error.sqlstate[:2] in ("08", "53", "57")
        raise DataSourceError("unreachable" if lost else "changed") from None


class DataReader:
    """`options`: of libpq, for the tests, which borrow a role of theirs."""

    def __init__(
        self, settings: Settings, *, resolver: Resolver = resolve, options: str | None = None
    ) -> None:
        self._settings = settings
        self._resolver = resolver
        self._options = options
        self._few = asyncio.Semaphore(AT_ONCE)

    @asynccontextmanager
    async def reading(
        self, target: Target, *, email: str, timezone: str = "UTC"
    ) -> AsyncIterator[Reading]:
        """`DataSourceError`, or `ApiError` for an address that is not allowed: before anything of
        the connection leaves Forge."""
        try:
            with anyio.fail_after(READING_SECONDS):
                async with self._few:
                    place = await place_of(target.host, target.port, self._settings, self._resolver)
                    connection = await self._connected(target, place)
                    try:
                        reading = Reading(connection)
                        await self._begin(connection, target.kind, email, timezone)
                        await _check_role(reading)
                        yield reading
                    finally:
                        with anyio.CancelScope(shield=True):
                            await connection.close()
        except TimeoutError:
            raise DataSourceError("timeout") from None

    async def _connected(
        self, target: Target, place: Place
    ) -> psycopg.AsyncConnection[tuple[Any, ...]]:
        with _authority(target.certificate) as authority:
            try:
                return await psycopg.AsyncConnection.connect(
                    host=place.host,
                    hostaddr=place.address,
                    port=place.port,
                    dbname=target.database,
                    user=target.username,
                    password=target.password.get_secret_value(),
                    sslmode="verify-full" if place.encrypted else "disable",
                    sslrootcert=authority,
                    gssencmode="disable",
                    connect_timeout=CONNECT_SECONDS,
                    client_encoding="utf8",
                    application_name="forge",
                    options=self._options,
                    autocommit=True,
                    prepare_threshold=None,  # a pooler may give another session to the next one
                )
            except psycopg.errors.ConnectionTimeout:
                raise DataSourceError("unreachable") from None  # nobody there: not a long reading
            except psycopg.Error as error:
                raise DataSourceError(_why(str(error))) from None
            except UnicodeError:
                raise DataSourceError("refused") from None

    async def _begin(
        self,
        connection: psycopg.AsyncConnection[tuple[Any, ...]],
        kind: DataSourceKind,
        email: str,
        timezone: str,
    ) -> None:
        """The identity goes with the transaction and ends with it: a pooler gives the session to
        somebody else next."""
        settings = {
            "search_path": "pg_catalog",
            "statement_timeout": str(STATEMENT_MILLISECONDS),
            "lock_timeout": "2000",
            "idle_in_transaction_session_timeout": str(READING_SECONDS * 1000),
            "DateStyle": "ISO, YMD",
            "TimeZone": timezone,
            "forge.user_email": email,
        }
        if kind == "supabase":  # what `auth.jwt()` reads in the policies
            settings["request.jwt.claims"] = json.dumps({"email": email})
        with _closed():
            await connection.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            for name, value in settings.items():
                await connection.execute("SELECT set_config(%s, %s, true)", (name, value))


async def _check_role(reading: Reading) -> None:
    if (await reading.every(_PRIVILEGED))[0][0]:
        raise DataSourceError("privileged")
    if (await reading.every(_CAN_WRITE))[0][0]:
        raise DataSourceError("can_write")


@contextmanager
def _authority(certificate: str | None) -> Iterator[str]:
    """The authorities that may sign the certificate of the server: those of everybody, or the one
    that was given. libpq only reads a file."""
    if certificate is None:
        yield certifi.where()
        return
    with tempfile.TemporaryDirectory(prefix="forge-ca-") as folder:
        path = Path(folder) / "authority.pem"
        path.write_text(certificate, encoding="utf-8")
        yield str(path)


def _why(message: str) -> Any:
    """libpq only gives a text, whose words are read and never kept."""
    said = message.lower()
    if "certificate" in said or "ssl" in said:
        return "certificate"
    if "timeout" in said or "timed out" in said:
        return "timeout"
    # What the server itself answers starts with its severity, « FATAL », « FATALE »…
    return "refused" if "fatal" in said else "unreachable"
