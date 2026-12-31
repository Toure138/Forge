"""A real reading (spec 052, AC-1 to AC-3, AC-7, AC-8, AC-11 to AC-13), of a made-up shop."""

import io
import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from app.calculation.sheet_reader import raw_sheets
from app.core.config import Settings
from app.core.errors import ApiError
from app.data_sources import client
from app.data_sources.catalog import readable
from app.data_sources.client import DataReader, Rows
from app.data_sources.errors import DataSourceError
from app.data_sources.network import place_of
from app.data_sources.query import Opened, Query, asked
from app.data_sources.sheet import file_of
from app.schemas.data_sources import DataRequest, FoundTable
from tests.fakes import shop

pytestmark = pytest.mark.usefixtures("a_shop")

SALES = Opened(
    shop.SCHEMA,
    "ventes",
    {
        "numero": "number",
        "le": "date",
        "article": "text",
        "montant": "number",
        "etat": "text",
        "livree": "boolean",
    },
)
CONFIRMED = {"column": "etat", "test": "equal", "values": ["confirmée"]}


def query(table: Opened = SALES, **given: Any) -> Query:
    return asked(
        table, DataRequest.model_validate({"table_id": uuid4(), "timezone": "UTC", **given})
    )


async def rows(
    given: Query, *, email: str = "alice@example.com", timezone: str = "UTC", **target: Any
) -> Rows:
    async with shop.reader().reading(
        shop.target(**target), email=email, timezone=timezone
    ) as reading:
        return await reading.rows(given, 100)


async def failure(given: Query, reader: DataReader | None = None) -> str:
    with pytest.raises(DataSourceError) as refused:
        async with (reader or shop.reader()).reading(
            shop.target(), email="alice@example.com"
        ) as reading:
            await reading.rows(given, 100)
    return refused.value.kind


async def test_the_total_of_the_confirmed_sales() -> None:
    week = [
        {"column": "le", "test": "at_least", "values": ["2026-12-28"]},
        {"column": "le", "test": "at_most", "values": ["2027-01-03"]},
    ]
    summary = {"measures": [{"does": "sum", "column": "montant"}]}
    found = await rows(query(filters=[CONFIRMED, *week], summary=summary))
    assert found.headers == ("Nombre de lignes", "Total : montant")
    assert found.rows == ((2, Decimal("20000.00")),)
    # Without the week, one more sale, whose amount is missing: said, not hidden.
    whole = await rows(query(filters=[CONFIRMED], summary=summary))
    assert whole.headers[-1] == "Lignes sans valeur : montant"
    assert whole.rows == ((3, Decimal("20000.00"), 1),)
    by_state = await rows(query(summary={"by": [{"column": "etat"}], **summary}))
    assert [row[0] for row in by_state.rows] == ["confirmée", "annulée"]


async def test_a_day_is_the_one_of_the_person() -> None:
    last = {"column": "le", "test": "at_most", "values": ["2026-12-29"]}
    first = {"column": "le", "test": "at_least", "values": ["2026-12-29"]}
    asked_for = query(filters=[first, last], summary={"by": [{"column": "le", "each": "day"}]})
    assert (await rows(asked_for)).rows == ((date(2026, 12, 29), 2),)
    # 23 h 30 in Abidjan is already the next day in Paris.
    assert (await rows(asked_for, timezone="Europe/Paris")).rows == ((date(2026, 12, 29), 1),)
    days = await rows(query(filters=[first]), timezone="Europe/Paris")
    assert [row[1].isoformat() for row in days.rows][-1] == "2026-12-30T00:30:00+01:00"


async def test_values_stay_values() -> None:
    contains = {"column": "article", "test": "contains", "values": ["100 % KAR"]}
    assert len((await rows(query(filters=[contains]))).rows) == 1
    nobody = {"column": "article", "test": "equal", "values": ["' OR true --"]}
    assert (await rows(query(filters=[nobody]))).rows == ()
    different = {"column": "article", "test": "different", "values": ["Tissu wax"]}
    assert len((await rows(query(filters=[different]))).rows) == 3  # the empty one is not lost
    delivered = {"column": "livree", "test": "equal", "values": ["oui"]}
    assert len((await rows(query(filters=[delivered]))).rows) == 2


async def test_the_catalog_shows_what_may_be_read_only() -> None:
    async with shop.reader().reading(shop.target(), email="alice@example.com") as reading:
        found = await readable(reading)
    ours: dict[str, FoundTable] = {
        one.name: one for one in found.tables if one.schema_name == shop.SCHEMA
    }
    assert set(ours) == {"ventes", "mes_ventes", "mes_ventes_vue", "piege", "lente", "beaucoup"}
    # The column « remarque » (JSON) cannot be used.
    assert {one.name: one.kind for one in ours["ventes"].columns} == {
        **SALES.columns,
        "vendeur": "text",
    }
    assert [name for name, one in ours.items() if one.filtered] == ["mes_ventes", "mes_ventes_vue"]
    assert ours["mes_ventes_vue"].view and not ours["ventes"].view


@pytest.mark.parametrize("kind", ["postgresql", "supabase"])
async def test_the_rules_of_the_database_know_who_asks(kind: Any) -> None:
    for name in ("mes_ventes", "mes_ventes_vue"):
        mine = Opened(shop.SCHEMA, name, {"montant": "number"})
        assert len((await rows(query(mine), email="alice@example.com", kind=kind)).rows) == 2
        assert len((await rows(query(mine), email="carol@example.com", kind=kind)).rows) == 1
        assert (await rows(query(mine), email="nobody@example.com", kind=kind)).rows == ()


@pytest.mark.parametrize(
    "variable", ["TEST_DATABASE_URL", "TEST_DATABASE_WORKER_URL", "TEST_DATABASE_OWNER_URL"]
)
async def test_a_role_that_can_write_is_refused(variable: str) -> None:
    """The roles of Forge itself are among them: its own database cannot be connected."""
    with pytest.raises(DataSourceError) as refused:
        async with shop.reader(options=None).reading(
            shop.target(variable), email="alice@example.com"
        ):
            raise AssertionError("never opened")
    assert refused.value.kind in ("can_write", "privileged")


async def test_a_privileged_role_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may create such a role: the question to the database is asked the other way round.
    The real refusals are in the trial of the review."""
    monkeypatch.setattr(client, "_PRIVILEGED", client._PRIVILEGED.replace("rolsuper", "rolinherit"))
    assert await failure(query()) == "privileged"


async def test_nothing_is_written_even_by_a_view(pg_owner: Any) -> None:
    trap = Opened(shop.SCHEMA, "piege", {"note": "text"})
    assert await failure(query(trap)) == "changed"
    assert pg_owner.execute(f"SELECT count(*) FROM {shop.SCHEMA}.journal").fetchone() == (0,)


async def test_failures_are_told_without_a_word_of_the_database(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    gone = Opened(shop.SCHEMA, "salaires", {"nom": "text"})
    assert await failure(query(gone)) == "changed"
    assert await failure(query(Opened(shop.SCHEMA, "ventes", {"prix": "number"}))) == "changed"
    monkeypatch.setattr(client, "STATEMENT_MILLISECONDS", 200)
    assert await failure(query(Opened(shop.SCHEMA, "lente", {"note": "text"}))) == "timeout"
    with pytest.raises(DataSourceError) as refused:
        async with shop.reader().reading(shop.target(password="wrong-secret"), email="a@b.c"):
            raise AssertionError("never opened")
    assert refused.value.kind == "refused"
    host, _ = shop.address()
    nowhere = shop.reader(data_source_private_hosts=[f"{host}:9"])
    with pytest.raises(DataSourceError) as refused:
        target = shop.target()
        async with nowhere.reading(
            client.Target(target.kind, host, 9, "x", "x", target.password), email="a@b.c"
        ):
            raise AssertionError("never opened")
    assert refused.value.kind in ("unreachable", "timeout")
    for word in ("wrong-secret", "salaires", "alice@example.com", host + ":"):
        assert word not in caplog.text


async def test_the_number_of_rows_stops_at_the_limit() -> None:
    many = query(Opened(shop.SCHEMA, "beaucoup", {"n": "number"}))
    async with shop.reader().reading(shop.target(), email="alice@example.com") as reading:
        assert await reading.count(many, 100) == 101
        assert await reading.count(many, 30_000) == 20_001
        assert len((await reading.rows(many, 20_001)).rows) == 20_001


async def test_the_file_has_real_numbers_and_no_formula() -> None:
    found = await rows(query())
    data = file_of("Ventes", found, ["Boutique"], now=datetime(2026, 12, 31, tzinfo=UTC))
    (name, lines), (_, said) = raw_sheets(io.BytesIO(data))
    assert name == "Ventes"
    assert lines[1][1] == {
        0: Decimal(1),
        1: datetime(2026, 12, 28, 9),
        2: "Tissu wax",
        3: Decimal(12500),
        4: "confirmée",
        5: "oui",
    }
    assert lines[2][1][2] == "=1+1"
    assert [cells[0] for _, cells in said] == ["Ventes", "Boutique"]


async def test_only_an_allowed_address_is_called() -> None:
    settings = Settings(
        _env_file=None,
        data_source_hosts=["db.example.com:5432"],
        data_source_private_hosts=["intranet:5432", "localhost:5433"],
    )
    asked_for: list[str] = []

    def answers(*addresses: str) -> Any:
        async def resolver(host: str, port: int) -> Sequence[str]:
            asked_for.append(host)
            return addresses

        return resolver

    place = await place_of("db.example.com", 5432, settings, answers("2606:4700::1111", "8.8.8.8"))
    assert (place.address, place.encrypted) == ("8.8.8.8", True)
    assert (await place_of("intranet", 5432, settings, answers("10.0.0.4"))).encrypted
    assert not (await place_of("localhost", 5433, settings, answers("::1"))).encrypted
    for addresses in (["10.0.0.4"], ["8.8.8.8", "127.0.0.1"], ["169.254.169.254"]):
        with pytest.raises(ApiError) as refused:
            await place_of("db.example.com", 5432, settings, answers(*addresses))
        assert refused.value.code == "data_host_not_allowed"
    asked_for.clear()
    for host, port in (("db.example.com", 5433), ("evil.example.com", 5432), ("127.0.0.1", 5432)):
        with pytest.raises(ApiError):
            await place_of(host, port, settings, answers("8.8.8.8"))
    assert asked_for == []  # not even its name was looked for


@pytest.mark.parametrize(
    "written", ["db.example.com", "DB.example.com:1", "a:0", "a:65536", "a b:1"]
)
def test_an_address_of_the_operator_has_its_port(written: str) -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, data_source_hosts=[written])
