"""Forge and data.gouv.fr: only its two hosts, only what was typed (spec 051, AC-7, AC-9)."""

import pytest

from app.public_data.client import PublicData
from app.public_data.reading import PublicDataError
from app.tool_servers.limits import ToolLimits
from tests.fakes.clock import FakeClock
from tests.fakes.public_data import CONTENT, CSV, DATASET, FILES, FakePublicData
from tests.services.test_tool_server_network import PRIVATE

ADDRESS = f"{FILES}/marches-2026.csv"


def _client(fake: FakePublicData, clock: FakeClock, **limits: float) -> PublicData:
    return PublicData(
        clock,
        resolver=fake.resolver,
        transport=fake.transport,
        limits=ToolLimits(**limits),  # type: ignore[arg-type]
    )


async def _read(client: PublicData, address: str | None) -> bytes:
    async with client.file(address) as chunks:
        return b"".join([chunk async for chunk in chunks])


async def test_only_what_was_typed_or_received_leaves(clock: FakeClock) -> None:
    fake = FakePublicData()
    client = _client(fake, clock)
    await client.search("marchés du nord", 2)
    await client.dataset(DATASET)
    await client.preview(CSV)
    assert fake.sent == [
        ("search_datasets", {"query": "marchés du nord", "page": 2, "page_size": 10}),
        ("get_dataset_info", {"dataset_id": DATASET}),
        ("list_dataset_resources", {"dataset_id": DATASET}),
        ("query_resource_data", {"resource_id": CSV, "page_size": 5}),
    ]
    assert {request.headers["host"] for request in fake.requests} == {"mcp.data.gouv.fr"}
    for request in fake.requests:
        assert "authorization" not in request.headers and "cookie" not in request.headers


async def test_the_file_is_taken_whole_from_its_only_host(clock: FakeClock) -> None:
    fake = FakePublicData()
    assert await _read(_client(fake, clock), ADDRESS) == CONTENT
    (request,) = fake.requests
    assert request.url.host == "8.8.4.4" and request.headers["host"] == "static.data.gouv.fr"


@pytest.mark.parametrize(
    "address",
    [
        None,
        "https://ville.example.com/marches.csv",
        "http://static.data.gouv.fr/a.csv",
        "https://static.data.gouv.fr:8443/a.csv",
        "https://static.data.gouv.fr@voleur.example.com/a.csv",
        "https://127.0.0.1/a.csv",
        "file:///etc/passwd",
    ],
)
async def test_a_file_of_another_site_is_never_asked(clock: FakeClock, address: str | None) -> None:
    fake = FakePublicData()
    with pytest.raises(PublicDataError) as error:
        await _read(_client(fake, clock), address)
    assert error.value.kind == "elsewhere"
    assert fake.requests == [] and fake.resolver.calls == []


@pytest.mark.parametrize("address", PRIVATE[:4])
async def test_an_address_that_is_not_public_is_not_called(clock: FakeClock, address: str) -> None:
    fake = FakePublicData()
    fake.resolver.addresses = {
        "mcp.data.gouv.fr": ["8.8.8.8", address],
        "static.data.gouv.fr": [address],
    }
    client = _client(fake, clock)
    for call in (client.search("marchés", 1), _read(client, ADDRESS)):
        with pytest.raises(PublicDataError) as error:
            await call
        assert error.value.kind == "unreachable"
    assert fake.requests == []


async def test_failures_have_a_closed_reason(clock: FakeClock) -> None:
    fake = FakePublicData(failure="redirect", file_failure="redirect")
    client = _client(fake, clock)
    for call in (client.search("marchés", 1), _read(client, ADDRESS)):
        with pytest.raises(PublicDataError) as error:
            await call
        assert error.value.kind == "unreachable"
    assert len(fake.requests) == 2  # the redirection is not followed
    fake.file_failure = "missing"
    with pytest.raises(PublicDataError) as error:
        await _read(client, ADDRESS)
    assert error.value.kind == "not_found"
    fake.failure = "slow"
    with pytest.raises(PublicDataError) as error:
        await _client(fake, clock, call_timeout=0.05).search("marchés", 1)
    assert error.value.kind == "timeout"


async def test_the_state_is_the_real_one_and_kept_a_minute(clock: FakeClock) -> None:
    fake = FakePublicData()
    client = _client(fake, clock)
    assert await client.answers() is True
    fake.failure = "network"
    assert await client.answers() is True  # kept
    clock.advance(seconds=61)
    assert await client.answers() is False
    clock.advance(seconds=61)
    fake.failure, fake.tools = None, frozenset({"search_datasets"})
    assert await client.answers() is False  # it answers, but no longer has what Forge uses
