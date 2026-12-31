"""A made-up shop in a schema of `forge_test`, and a role that only reads it (spec 052).

The roles of Forge cannot create one: the reader is `forge_self_reader`, which cannot write
anywhere, borrowed by the owner of the schema with an option of libpq.
"""

from collections.abc import Sequence
from typing import Any, Final

import psycopg
from pydantic import SecretStr
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.data_sources.client import DataReader, Target
from app.schemas.data_sources import DataSourceKind
from tests.conftest import database_url_from_env

SCHEMA: Final = "shop_of_tests"
READER: Final = "forge_self_reader"
OPTIONS: Final = f"-c role={READER}"
SHOP: Final = f"""
    DROP SCHEMA IF EXISTS {SCHEMA} CASCADE;
    CREATE SCHEMA {SCHEMA};
    CREATE TYPE {SCHEMA}.etat AS ENUM ('confirmée', 'annulée');
    CREATE TABLE {SCHEMA}.ventes (
        numero integer PRIMARY KEY, le timestamptz NOT NULL, article text, montant numeric(12, 2),
        etat {SCHEMA}.etat NOT NULL, livree boolean, remarque jsonb, vendeur text);
    INSERT INTO {SCHEMA}.ventes VALUES
        (1, '2026-12-28 09:00+00', 'Tissu wax', 12500, 'confirmée', true, '{{}}', 'awa@e.fr'),
        (2, '2026-12-29 10:30+00', '=1+1', 7500, 'confirmée', false, '{{}}', 'awa@e.fr'),
        (3, '2026-12-29 23:30+00', '100 % karité', 4000, 'annulée', NULL, '{{}}', 'koffi@e.fr'),
        (4, '2026-11-30 08:00+00', NULL, NULL, 'confirmée', true, '{{}}', 'koffi@e.fr');
    CREATE TABLE {SCHEMA}.salaires (nom text, montant numeric);
    INSERT INTO {SCHEMA}.salaires VALUES ('secret-de-paie', 1);
    CREATE TABLE {SCHEMA}.mes_ventes (vendeur text, montant numeric);
    INSERT INTO {SCHEMA}.mes_ventes VALUES
        ('alice@example.com', 10), ('alice@example.com', 20), ('carol@example.com', 5);
    ALTER TABLE {SCHEMA}.mes_ventes ENABLE ROW LEVEL SECURITY;
    CREATE POLICY les_siennes ON {SCHEMA}.mes_ventes FOR SELECT TO {READER} USING (
        vendeur = coalesce(current_setting('request.jwt.claims', true)::json ->> 'email',
                           current_setting('forge.user_email', true)));
    CREATE VIEW {SCHEMA}.mes_ventes_vue WITH (security_invoker = true)
        AS SELECT * FROM {SCHEMA}.mes_ventes;
    CREATE TABLE {SCHEMA}.journal (note text);
    CREATE FUNCTION {SCHEMA}.ecrire() RETURNS text LANGUAGE plpgsql SECURITY DEFINER AS
        $$ BEGIN INSERT INTO {SCHEMA}.journal VALUES ('écrit'); RETURN 'écrit'; END $$;
    CREATE VIEW {SCHEMA}.piege AS SELECT {SCHEMA}.ecrire() AS note;
    CREATE FUNCTION {SCHEMA}.attendre() RETURNS text LANGUAGE sql VOLATILE AS
        $$ SELECT pg_catalog.pg_sleep(5)::text $$;
    CREATE VIEW {SCHEMA}.lente AS SELECT {SCHEMA}.attendre() AS note;
    CREATE VIEW {SCHEMA}.beaucoup AS SELECT g AS n FROM pg_catalog.generate_series(1, 20001) AS g;
    GRANT USAGE ON SCHEMA {SCHEMA} TO {READER};
    GRANT SELECT ON {SCHEMA}.ventes, {SCHEMA}.mes_ventes, {SCHEMA}.mes_ventes_vue, {SCHEMA}.piege,
        {SCHEMA}.lente, {SCHEMA}.beaucoup TO {READER};
"""


def make(owner: psycopg.Connection[Any]) -> None:
    owner.execute(SHOP)  # type: ignore[arg-type]
    owner.commit()


def drop(owner: psycopg.Connection[Any]) -> None:
    owner.rollback()
    owner.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
    owner.commit()


def address() -> tuple[str, int]:
    url = make_url(database_url_from_env("TEST_DATABASE_OWNER_URL"))
    return str(url.host), int(url.port or 5432)


def host_settings() -> dict[str, Any]:
    host, port = address()
    return {"data_source_private_hosts": [f"{host}:{port}"]}


def target(
    variable: str = "TEST_DATABASE_OWNER_URL",
    *,
    kind: DataSourceKind = "postgresql",
    password: str | None = None,
) -> Target:
    url = make_url(database_url_from_env(variable))
    host, port = address()
    return Target(
        kind=kind,
        host=host,
        port=port,
        database=str(url.database),
        username=str(url.username),
        password=SecretStr(str(url.password) if password is None else password),
    )


def reader(options: str | None = OPTIONS, **settings: Any) -> DataReader:
    async def here(host: str, port: int) -> Sequence[str]:
        return ["127.0.0.1"]

    return DataReader(
        Settings(_env_file=None, **{**host_settings(), **settings}), resolver=here, options=options
    )
