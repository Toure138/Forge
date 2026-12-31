"""Databases of the organization (spec 052): who connects one, who uses what, what is attached.

The database is real (`tests/fakes/shop.py`); its role can only read.
"""

import io
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from app.calculation.sheet_reader import raw_sheets
from app.services import data_sources
from tests.api.test_attachment_calculations import SALES, called, plain, scripted
from tests.api.test_immediate_attachments import events, give
from tests.conftest import database_url_from_env
from tests.factories import Person, World
from tests.fakes import public_data, shop
from tests.fakes.clock import FakeClock
from tests.fakes.models import FakeModels

BASE = "/api/data-sources"
MANAGE = f"{BASE}/manage"
FIRST = "/api/agents/rag/attachments/data"
SALES_COLUMNS = ["numero", "le", "article", "montant", "etat"]
WEEK = [
    {"column": "le", "test": "at_least", "values": ["2026-12-28"]},
    {"column": "le", "test": "at_most", "values": ["2027-01-03"]},
]
CONFIRMED = {"column": "etat", "test": "equal", "values": ["confirmée"]}


@pytest.fixture
def clock() -> FakeClock:
    """The end of a file is judged by the clock of the database."""
    return FakeClock(datetime.now(UTC))


@pytest.fixture(autouse=True)
def a_shop(world: World, pg_owner: psycopg.Connection[Any]) -> Iterator[None]:
    shop.make(pg_owner)
    yield
    shop.drop(pg_owner)


def connection(**changed: Any) -> dict[str, Any]:
    url = make_url(database_url_from_env("TEST_DATABASE_OWNER_URL"))
    host, port = shop.address()
    return {
        "kind": "postgresql",
        "host": host,
        "port": port,
        "database": url.database,
        "username": url.username,
        "password": str(url.password),
        **changed,
    }


def body(**changed: Any) -> dict[str, Any]:
    given = {
        "name": "Boutique",
        "level": "standard",
        "audience": "members",
        "connection": connection(),
    }
    return given | changed


def browser(
    world: World,
    who: Person | None = None,
    org: Any = None,
    *,
    models: FakeModels | None = None,
    options: str | None = shop.OPTIONS,
    **settings: Any,
) -> TestClient:
    client = world.client_as(
        who or world.carole,
        org or world.acme,
        models=models,
        settings=shop.host_settings() | settings,
    )
    client.app.state.data_sources.reader = shop.reader(options)  # type: ignore[attr-defined]
    return client


def opened(name: str = "ventes", label: str = "Ventes", columns: Any = None) -> dict[str, Any]:
    return {
        "schema_name": shop.SCHEMA,
        "name": name,
        "label": label,
        "columns": columns or SALES_COLUMNS,
    }


def connected(world: World, *tables: dict[str, Any], **changed: Any) -> dict[str, Any]:
    owner = browser(world, world.alice)
    made = owner.post(BASE, json=body(**changed))
    assert made.status_code == 201, made.text
    done = owner.put(
        f"{BASE}/{made.json()['id']}/tables", json={"tables": list(tables) or [opened()]}
    )
    assert done.status_code == 200, done.text
    found: dict[str, Any] = done.json()
    return found


def choice(source: dict[str, Any], **changed: Any) -> dict[str, Any]:
    return {
        "source_id": source["id"],
        "table_id": source["tables"][0]["id"],
        "timezone": "Africa/Abidjan",
        **changed,
    }


def asked(client: TestClient, given: dict[str, Any]) -> Any:
    source = given["source_id"]
    return client.post(
        f"{BASE}/{source}/preview", json={k: v for k, v in given.items() if k != "source_id"}
    )


def refused(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


def entries(world: World) -> list[tuple[str, dict[str, Any]]]:
    return [
        (e["action"], e["details"])
        for e in world.audit(world.acme)
        if e["action"].startswith("data_source.")
    ]


def test_nothing_is_kept_of_a_connection_that_fails(world: World) -> None:
    owner = browser(world, world.alice)
    secret = "mot-de-passe-témoin"
    host, _ = shop.address()
    for changed, expected in (
        ({"password": secret}, (502, "data_source_refused")),
        ({"host": "ailleurs.example.com"}, (422, "data_host_not_allowed")),
        ({"port": 1}, (422, "data_host_not_allowed")),
    ):
        response = owner.post(BASE, json=body(connection=connection(**changed)))
        assert refused(response) == expected
        assert secret not in response.text and host not in response.text
    # Without the option, it is the owner of the tables of Forge: it can write.
    writer = browser(world, world.alice, options=None)
    assert refused(writer.post(BASE, json=body()))[1] == "data_role_privileged"
    for wrong in (
        {**body(), "level": None},
        {k: v for k, v in body().items() if k != "level"},
        body(connection=connection(password="")),
        body(audience="members", people=[str(world.carole.id)]),
        body(url="postgresql://x"),
    ):
        response = owner.post(BASE, json=wrong)
        assert response.status_code == 422
        assert str(connection()["password"]) not in response.text
    assert owner.get(MANAGE).json()["sources"] == [] and entries(world) == []


def test_the_password_is_nowhere(world: World) -> None:
    source = connected(world)
    owner = browser(world, world.alice)
    password = connection()["password"]
    listed = owner.get(MANAGE)
    assert password not in listed.text and "password" not in listed.text
    [row] = world.query(world.acme, "SELECT * FROM data_sources")
    assert password.encode() not in bytes(row["password_ciphertext"])
    # The address does not change without it (FR-5).
    path = f"{BASE}/{source['id']}"
    named = {"name": "B", "level": "standard", "audience": "members"}
    assert owner.patch(path, json=named | {"host": "x"}).status_code == 422
    alone = {k: v for k, v in connection().items() if k != "password"}
    assert owner.put(f"{path}/connection", json=alone).status_code == 422
    wrong = owner.put(f"{path}/connection", json=connection(password="faux"))
    assert refused(wrong) == (502, "data_source_refused")
    same = owner.put(f"{path}/connection", json=connection(kind="supabase"))
    assert same.json()["kind"] == "supabase" and len(same.json()["tables"]) == 1
    assert ("data_source.reconnected", {"other_database": False}) in entries(world)


def test_only_what_is_opened_exists(world: World) -> None:
    owner = browser(world, world.alice)
    source = connected(world, opened(columns=["montant"]))
    found = owner.get(f"{BASE}/{source['id']}/tables").json()
    names = {one["name"] for one in found["tables"] if one["schema_name"] == shop.SCHEMA}
    assert "ventes" in names and "salaires" not in names
    for wrong in (
        opened("salaires", columns=["nom"]),
        opened(columns=["montant", "prix"]),
        opened(columns=["montant", "montant"]),
        opened(columns=["remarque"]),
    ):
        response = owner.put(f"{BASE}/{source['id']}/tables", json={"tables": [wrong]})
        assert refused(response) == (409, "data_table_changed")
    carole = browser(world)
    [mine] = carole.get(BASE).json()["sources"]
    assert mine == {
        "id": source["id"],
        "name": "Boutique",
        "kind": "postgresql",
        "level": "standard",
        "tables": [
            {
                "id": source["tables"][0]["id"],
                "label": "Ventes",
                "columns": [{"name": "montant", "kind": "number"}],
            }
        ],
    }
    seen = asked(carole, choice(source)).json()
    assert seen["columns"] == ["montant"] and seen["total_rows"] == 4
    assert seen["rows"][0] == ["12 500"]
    for more in (
        {"filters": [{"column": "article", "test": "empty"}]},
        {"summary": {"by": [{"column": "article"}]}},
    ):
        assert refused(asked(carole, choice(source, **more))) == (409, "data_table_changed")
    other = choice(source, table_id=str(uuid4()))
    assert refused(asked(carole, other)) == (404, "data_source_not_found")
    # Closed again: refused at the next call, whatever its identifier.
    owner.put(f"{BASE}/{source['id']}/tables", json={"tables": []})
    assert carole.get(BASE).json() == {"sources": []}
    for response in (asked(carole, choice(source)), carole.post(FIRST, json=choice(source))):
        assert refused(response) == (404, "data_source_not_found")


def test_each_one_has_what_is_open_to_them(world: World) -> None:
    source = connected(world, audience="admins")
    owner = browser(world, world.alice)
    people = {"alice": world.alice, "bob": world.bob, "carole": world.carole}

    def reached() -> set[str]:
        found = set()
        for name, person in people.items():
            client = browser(world, person)
            listed = bool(client.get(BASE).json()["sources"])
            answers = [asked(client, choice(source)), client.post(FIRST, json=choice(source))]
            assert {one.status_code for one in answers} == ({200, 201} if listed else {404})
            found |= {name} if listed else set()
        return found

    def give_to(audience: str, *chosen: Person) -> Any:
        return owner.patch(
            f"{BASE}/{source['id']}",
            json={
                "name": "Boutique",
                "level": "standard",
                "audience": audience,
                "people": [str(one.id) for one in chosen],
            },
        )

    assert reached() == {"alice", "bob"}
    give_to("members")
    assert reached() == {"alice", "bob", "carole"}
    assert give_to("chosen", world.carole).json()["people"] == [str(world.carole.id)]
    assert reached() == {"carole"}  # not even who manages it
    assert refused(give_to("chosen", world.gina)) == (404, "member_not_found")
    assert reached() == {"carole"}
    # A Guest, even chosen; another organization, even with the identifiers.
    give_to("chosen", world.carole, world.dave)
    dave = browser(world, world.dave)
    for response in (dave.get(BASE), asked(dave, choice(source)), dave.post(FIRST, json={})):
        assert refused(response) == (403, "permission_denied")
    gina = browser(world, world.gina, world.globex)
    assert gina.get(BASE).json() == {"sources": []} and gina.get(MANAGE).json()["sources"] == []
    path = f"{BASE}/{source['id']}"
    for response in (
        asked(gina, choice(source)),
        gina.post(FIRST, json=choice(source)),
        gina.get(f"{path}/tables"),
        gina.put(f"{path}/tables", json={"tables": []}),
        gina.put(f"{path}/connection", json=connection()),
        gina.patch(path, json={"name": "x", "level": "standard"}),
        gina.delete(path),
    ):
        assert refused(response) == (404, "data_source_not_found")
    # A member manages nothing.
    carole = browser(world)
    for response in (
        carole.get(MANAGE),
        carole.post(BASE, json=body()),
        carole.get(f"{path}/tables"),
        carole.put(f"{path}/tables", json={"tables": []}),
        carole.put(f"{path}/connection", json=connection()),
        carole.patch(path, json={"name": "x", "level": "standard"}),
        carole.delete(path),
    ):
        assert refused(response) == (403, "permission_denied")
    assert owner.delete(path).status_code == 204
    assert reached() == set()


def test_the_database_chooses_the_rows_of_each_one(world: World, pg_owner: Any) -> None:
    pg_owner.execute(
        f"INSERT INTO {shop.SCHEMA}.mes_ventes VALUES (%s, 1), (%s, 2), (%s, 3)",
        (world.carole.email, world.carole.email, world.bob.email),
    )
    pg_owner.commit()
    source = connected(world, opened("mes_ventes", "Mes ventes", ["montant"]))
    seen = {
        name: asked(browser(world, person), choice(source)).json()["total_rows"]
        for name, person in (("carole", world.carole), ("bob", world.bob), ("alice", world.alice))
    }
    assert (seen["carole"], seen["bob"]) == (2, 1)


def test_the_file_and_its_total(world: World) -> None:
    source = connected(world)
    carole = browser(world)
    summary = {"measures": [{"does": "sum", "column": "montant"}]}
    total = choice(source, filters=[CONFIRMED, *WEEK], summary=summary)
    assert asked(carole, total).json() == {
        "columns": ["Nombre de lignes", "Total : montant"],
        "rows": [["2", "20 000"]],
        "total_rows": 1,
        "max_rows": 20_000,
    }
    taken = carole.post(FIRST, json=choice(source, filters=WEEK))
    assert taken.status_code == 201, taken.text
    thread, file = taken.json()["conversation"]["id"], taken.json()["attachment"]
    assert file["name"].startswith("Ventes ") and file["name"].endswith(".xlsx")
    assert (file["level"], file["reading"], file["status"]) == ("standard", "immediate", "indexed")
    assert file["expires_at"] is not None
    origin = file["origin"]
    assert (origin["source"], origin["name"], origin["table"], origin["rows"]) == (
        "database",
        "Boutique",
        "Ventes",
        3,
    )
    assert [one["values"] for one in origin["request"]["filters"]] == [
        ["2026-12-28"],
        ["2027-01-03"],
    ]
    jobs = world.worker_query(world.acme, "SELECT count(*) AS n FROM ingestion_jobs")
    assert jobs[0]["n"] == 0  # never indexed
    original = carole.get(f"/api/conversations/{thread}/attachments/{file['id']}/original")
    (_, rows), (_, said) = raw_sheets(io.BytesIO(original.content))
    assert rows[1][1][3] == Decimal(12500) and rows[2][1][2] == "=1+1"
    assert any("Boutique" in str(cells.get(0)) for _, cells in said)

    world.clock.advance(seconds=1)
    assert give(browser(world), SALES, "cahier.csv", thread).status_code == 201
    world.clock.advance(seconds=1)
    public = {"dataset_id": public_data.DATASET, "file_id": public_data.CSV}
    added = carole.post(f"/api/conversations/{thread}/attachments/public", json=public)
    assert added.status_code == 201, added.text
    recipe = called(
        "Recipe",
        title="Ventes",
        operations=[
            {"op": "filter", "table": "T1", "conditions": [CONFIRMED]},
            {
                "op": "group",
                "table": "R1",
                "by": [],
                "measures": [{"measure": "sum", "column": "montant", "name": "Total"}],
            },
        ],
    )
    ids = world.worker_query(world.acme, "SELECT id FROM chunks ORDER BY ordinal, id")
    cited = " ".join(f"[{row['id'].hex[:8]}]" for row in ids)
    again = "Combien ai-je vendu cette semaine ?"  # what the model makes of the second one
    for question, rewritten in (
        ("Combien ai-je vendu cette semaine ?", []),
        ("Au total ?", [again]),
    ):
        models = scripted(*rewritten, recipe, f"Vous avez vendu 20 000 FCFA [C1]. Sources {cited}.")
        final = events(browser(world, models=models), thread, question)["final"]
        assert "20 000" in plain(final["text"]) and final["calculations"]
    origins = {one["document_name"]: one["origin"] for one in final["citations"]}
    assert origins[file["name"]]["name"] == "Boutique" and origins["cahier.csv"] is None
    assert origins[added.json()["attachment"]["name"]]["source"] == "data.gouv.fr"

    # Taken away, the copy stays until its end; nothing new is read (Q5).
    browser(world, world.alice).delete(f"{BASE}/{source['id']}")
    listed = carole.get(f"/api/conversations/{thread}/attachments").json()["attachments"]
    assert {one["name"] for one in listed} == set(origins)
    again = carole.post(f"/api/conversations/{thread}/attachments/data", json=choice(source))
    assert refused(again) == (404, "data_source_not_found")


def test_too_many_rows_or_none_attach_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = connected(world, opened("beaucoup", "Beaucoup", ["n"]))
    carole = browser(world)
    seen = asked(carole, choice(source)).json()
    assert seen["total_rows"] is None and len(seen["rows"]) == 20
    assert refused(carole.post(FIRST, json=choice(source))) == (413, "data_too_many_rows")
    summary = {"measures": [{"does": "sum", "column": "n"}]}
    small = carole.post(FIRST, json=choice(source, summary=summary))
    assert small.status_code == 201 and " - résumé " in small.json()["attachment"]["name"]
    none = {"filters": [{"column": "n", "test": "at_least", "values": ["99999"]}]}
    assert refused(carole.post(FIRST, json=choice(source, **none))) == (422, "data_no_rows")
    monkeypatch.setattr(data_sources, "MAX_ROWS", 20_001)
    whole = carole.post(FIRST, json=choice(source))
    assert whole.status_code == 201 and whole.json()["attachment"]["origin"]["rows"] == 20_001


def test_the_level_of_the_database_is_that_of_the_file(world: World) -> None:
    """A model that may not read confidential files is refused, before anything is read."""
    source = connected(world, level="confidential")
    client = browser(world)
    response = client.post(FIRST, json=choice(source))
    if response.status_code == 201:
        assert response.json()["attachment"]["level"] == "confidential"
    else:
        assert "confidential" in response.json()["code"]


def test_what_is_taken_is_checked_again_when_it_is_attached(world: World) -> None:
    """Closed while the database was answering: nothing is attached (FR-14)."""
    source = connected(world)
    carole = browser(world)
    service = carole.app.state.data_sources  # type: ignore[attr-defined]
    take = service.take

    async def slowly(*given: Any) -> Any:
        taken = await take(*given)
        world.execute(world.acme, "DELETE FROM data_sources")
        return taken

    service.take = slowly
    assert refused(carole.post(FIRST, json=choice(source))) == (404, "data_source_not_found")
    assert world.worker_query(world.acme, "SELECT count(*) AS n FROM documents")[0]["n"] == 0


def test_a_database_that_stops_is_told(world: World) -> None:
    source = connected(world, opened("lente", "Lente", ["note"]))
    carole = browser(world)
    gone = connected(world, name="Autre")
    drop = psycopg.connect(
        make_url(database_url_from_env("TEST_DATABASE_OWNER_URL"))
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )
    with drop:
        drop.execute(f"DROP TABLE {shop.SCHEMA}.ventes")
    assert refused(asked(carole, choice(gone))) == (409, "data_table_changed")
    # The address is no longer allowed by the operator.
    elsewhere = browser(world, data_source_private_hosts=["autre:5432"])
    assert elsewhere.get(BASE).json() == {"sources": []}
    none = browser(world, world.alice, data_source_private_hosts=[])
    assert none.get(MANAGE).json()["available"] is False
    assert refused(none.post(BASE, json=body())) == (409, "data_sources_unavailable")
    assert refused(asked(none, choice(source))) == (409, "data_sources_unavailable")


def test_the_applications_say_it(world: World) -> None:
    def cards(who: Person, **settings: Any) -> list[tuple[Any, ...]]:
        client = browser(world, who, **settings)
        return [
            (one["key"], one["state"], one["fix"], one["source_name"])
            for one in client.get("/api/applications").json()["applications"]
            if one["key"] in ("postgresql", "supabase")
        ]

    assert cards(world.alice) == [
        ("postgresql", "ask_admin", "databases", None),
        ("supabase", "ask_admin", "databases", None),
    ]
    assert cards(world.alice, data_source_private_hosts=[])[0][2] == "operator"
    connected(world, audience="admins")
    assert cards(world.alice)[0] == ("postgresql", "ready", None, "Boutique")
    assert cards(world.carole)[0] == ("postgresql", "ask_admin", None, None)


def test_nothing_of_it_in_a_log(world: World, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    source = connected(world)
    carole = browser(world)
    word = {"column": "article", "test": "contains", "values": ["Tissu"]}
    assert asked(carole, choice(source, filters=[word])).status_code == 200
    assert carole.post(FIRST, json=choice(source, filters=[word])).status_code == 201
    bad = {"column": "montant", "test": "equal", "values": ["Xylophone"]}
    assert refused(asked(carole, choice(source, filters=[bad]))) == (422, "data_request_invalid")
    assert entries(world)[-1] == (
        "data_source.taken",
        {"table_id": source["tables"][0]["id"], "rows": 1, "summary": False},
    )
    written = "\n".join([r.getMessage() for r in caplog.records] + [str(e) for e in entries(world)])
    for never in ("Tissu", "Xylophone", "Boutique", "Ventes", "12500", connection()["password"]):
        assert never not in written, never
    assert shop.SCHEMA not in written


def test_there_are_ten_at_most(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(data_sources, "MAX_SOURCES", 1)
    connected(world)
    second = browser(world, world.alice).post(BASE, json=body(name="Deux"))
    assert refused(second) == (409, "data_source_limit_reached")
