from collections.abc import Iterator
from typing import Any

import psycopg
import pytest

from tests.fakes import shop


@pytest.fixture
def a_shop(migrated_db: Any, pg_owner: psycopg.Connection[Any]) -> Iterator[None]:
    shop.make(pg_owner)
    yield
    shop.drop(pg_owner)
