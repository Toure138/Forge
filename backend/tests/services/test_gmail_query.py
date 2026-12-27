"""Search words and Gmail IDs never become search operators or routes (spec 023, T010)."""

from datetime import UTC, datetime

import httpx

from app.drive.gmail import GmailClient, search_query
from app.drive.transport import GoogleOnlyTransport

SINCE = datetime(2026, 12, 19, tzinfo=UTC)


async def test_user_words_are_quoted_and_bounded() -> None:
    text = 'from:Alice OR -in:trash "Hello" (label:urgent)'
    expected = (
        f'after:{int(SINCE.timestamp())} -in:draft "from" "alice" "or" "in" "trash" '
        '"hello" "label" "urgent"'
    )
    assert search_query(text, SINCE) == expected
    assert search_query("A" * 100 + " x" * 30, SINCE).count('"') == 40
    assert '"' + "a" * 50 + '"' in search_query("A" * 100, SINCE)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={"messages": [{"id": "../send"}, {"id": "x?format=full"}, {"id": "a" * 65}]}
        )

    async with httpx.AsyncClient(
        transport=GoogleOnlyTransport(httpx.MockTransport(handler))
    ) as http:
        gmail = GmailClient(http)
        result = await gmail.search("synthetic-token", text, SINCE, 20)
        assert result.outcome == "found" and result.value == ()
        for bad in ("../send", "abc/attachments", "foo?format=full", "a" * 65, ""):
            assert (await gmail.message("synthetic-token", bad)).outcome == "gone"
    assert len(seen) == 1
    assert seen[0].url.params["q"] == expected
