"""Gmail's read-only client, with hostile responses and the fake transport (spec 023, T010)."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.drive.gmail import GmailClient
from app.drive.transport import GoogleOnlyTransport
from tests.fakes.gmail import GMAIL_READONLY, MESSAGES_PATH, GmailMessage
from tests.fakes.google import WORKSPACE_ACCOUNT, FakeGoogle

NOW = datetime(2026, 12, 26, 12, tzinfo=UTC)


async def test_search_filters_and_order() -> None:
    seen: list[httpx.Request] = []
    messages = {
        "old": GmailMessage("old", NOW - timedelta(days=2), "a@example.test", "Old", "paid"),
        "new": GmailMessage(
            "new", NOW, "b@example.test", "New", "paid", extra_headers={"Date": "1900"}
        ),
        "draft": GmailMessage("draft", NOW, "b@example.test", "Draft", "paid", labels=("DRAFT",)),
        "spam": GmailMessage("spam", NOW, "b@example.test", "Spam", "paid", labels=("SPAM",)),
        "trash": GmailMessage("trash", NOW, "b@example.test", "Trash", "paid", labels=("TRASH",)),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == MESSAGES_PATH:
            return httpx.Response(
                200,
                json={"messages": [{"id": name} for name in (*messages, "gone", "../send", "new")]},
            )
        name = request.url.path.rsplit("/", 1)[-1]
        if name == "gone":
            return httpx.Response(404)
        return httpx.Response(
            200,
            json=messages[name].response(full=False, metadata_headers=["From", "Subject", "Date"]),
        )

    async with httpx.AsyncClient(
        transport=GoogleOnlyTransport(httpx.MockTransport(handler))
    ) as http:
        gmail = GmailClient(http)
        result = await gmail.search("synthetic-token", "INVOICE", NOW - timedelta(days=7), 12)
        assert result.outcome == "found"
        assert result.value is not None
        assert [mail.gmail_id for mail in result.value] == ["new", "old"]
        first = result.value[0]
        assert (first.sender, first.subject, first.date) == ("b@example.test", "New", NOW)
        assert (await gmail.message("synthetic-token", "../send")).outcome == "gone"
    assert len(seen) == 7
    assert seen[0].url.params["maxResults"] == "12"
    assert all(r.method == "GET" for r in seen)
    assert all(r.url.params.get("format") == "metadata" for r in seen[1:])
    assert all(
        r.url.params.get_list("metadataHeaders") == ["From", "Subject", "Date"] for r in seen[1:]
    )


@pytest.mark.parametrize(
    ("failure", "outcome"),
    [
        (404, "gone"),
        (401, "refused"),
        (403, "refused"),
        (429, "unreachable"),
        (500, "unreachable"),
        ("network", "unreachable"),
        ("timeout", "unreachable"),
        ("big", "unreachable"),
        ("invalid", "unreachable"),
    ],
)
async def test_outcomes(failure: int | str, outcome: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "network":
            raise httpx.ConnectError("fake", request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout("fake", request=request)
        if failure == "big":
            return httpx.Response(
                200,
                json={
                    "id": "message_1",
                    "payload": {"body": {"data": "x" * (5 * 1024 * 1024 + 1)}},
                },
            )
        if failure == "invalid":
            return httpx.Response(200, content=b"not-json")
        assert isinstance(failure, int)
        return httpx.Response(failure)

    async with httpx.AsyncClient(
        transport=GoogleOnlyTransport(httpx.MockTransport(handler))
    ) as http:
        result = await GmailClient(http).message("synthetic-token", "message_1")
    assert result.outcome == outcome and result.value is None


async def test_read_only_with_fake_google() -> None:
    google = FakeGoogle()
    now = google.clock.now()
    google.gmail.add(WORKSPACE_ACCOUNT, GmailMessage("a", now, "a@test.example", "Subject", "Body"))
    token = google.issue_access_token(google.grant(WORKSPACE_ACCOUNT, (GMAIL_READONLY,)))
    async with httpx.AsyncClient(
        transport=GoogleOnlyTransport(httpx.MockTransport(google.handler))
    ) as http:
        gmail = GmailClient(http)
        found = await gmail.search(token, "", now - timedelta(days=1), 1)
        assert found.outcome == "found" and found.value and found.value[0].gmail_id == "a"
        read = await gmail.message(token, "a")
        assert read.outcome == "found" and read.value and read.value["id"] == "a"
        google.gmail.fail("metadata", 403)
        assert (await gmail.search(token, "", now - timedelta(days=1), 1)).outcome == "refused"
        google.gmail.fail("list", 503)
        assert (await gmail.search(token, "", now - timedelta(days=1), 1)).outcome == "unreachable"
