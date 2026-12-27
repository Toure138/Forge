"""The fake Gmail used by tests of the read-only workflow (spec 023, T009)."""

from datetime import timedelta

import httpx
import pytest

from tests.fakes.gmail import GMAIL_READONLY, MESSAGES_URL, GmailMessage
from tests.fakes.google import DRIVE_READONLY, GMAIL_ACCOUNT, WORKSPACE_ACCOUNT, FakeGoogle


def headers(
    google: FakeGoogle, account=WORKSPACE_ACCOUNT, scopes=(GMAIL_READONLY,)
) -> dict[str, str]:
    return {"Authorization": f"Bearer {google.issue_access_token(google.grant(account, scopes))}"}


def test_list_filters_and_account_isolation() -> None:
    google = FakeGoogle()
    now = google.clock.now()
    gmail = google.gmail
    gmail.add(WORKSPACE_ACCOUNT, GmailMessage("recent", now, "a@example.test", "invoice", "paid"))
    gmail.add(
        WORKSPACE_ACCOUNT,
        GmailMessage("old", now - timedelta(days=8), "b@example.test", "invoice", "paid"),
    )
    gmail.add(
        WORKSPACE_ACCOUNT,
        GmailMessage("draft", now, "c@example.test", "invoice", "paid", labels=("DRAFT",)),
    )
    gmail.add(
        WORKSPACE_ACCOUNT,
        GmailMessage("spam", now, "d@example.test", "invoice", "paid", labels=("SPAM",)),
    )
    gmail.add(
        WORKSPACE_ACCOUNT,
        GmailMessage("trash", now, "e@example.test", "invoice", "paid", labels=("TRASH",)),
    )
    gmail.add(WORKSPACE_ACCOUNT, GmailMessage("other", now, "f@example.test", "other", "paid"))
    gmail.add(GMAIL_ACCOUNT, GmailMessage("recent", now, "g@example.test", "private", "private"))
    q = f'after:{int((now - timedelta(days=7)).timestamp())} -in:draft "invoice" "paid"'
    with httpx.Client(transport=httpx.MockTransport(google.handler)) as client:
        mine = headers(google)
        response = client.get(MESSAGES_URL, params={"q": q, "maxResults": 20}, headers=mine)
        assert response.status_code == 200
        assert [m["id"] for m in response.json()["messages"]] == ["recent"]
        message = f"{MESSAGES_URL}/recent"
        metadata = client.get(
            message,
            params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]},
            headers=mine,
        ).json()
        assert metadata["internalDate"] == str(int(now.timestamp() * 1000))
        assert "body" not in metadata["payload"]
        assert any(h["value"] == "invoice" for h in metadata["payload"]["headers"])
        full = client.get(message, params={"format": "full"}, headers=mine).json()
        assert full["payload"]["body"]["data"]
        other = client.get(
            message, params={"format": "metadata"}, headers=headers(google, GMAIL_ACCOUNT)
        ).json()
        assert any(h["value"] == "private" for h in other["payload"]["headers"])


def test_missing_fault_and_read_only() -> None:
    google = FakeGoogle()
    gmail = google.gmail
    gmail.add(
        WORKSPACE_ACCOUNT, GmailMessage("x", google.clock.now(), "a@example.test", "Hi", "Text")
    )
    mine = headers(google)
    message = f"{MESSAGES_URL}/x"
    q = f"after:{int((google.clock.now() - timedelta(days=1)).timestamp())} -in:draft"
    with httpx.Client(transport=httpx.MockTransport(google.handler)) as client:
        gmail.remove(WORKSPACE_ACCOUNT, "x")
        assert client.get(message, params={"format": "full"}, headers=mine).status_code == 404
        gmail.fail("list", "network")
        with pytest.raises(httpx.ConnectError):
            client.get(MESSAGES_URL, params={"q": q, "maxResults": 20}, headers=mine)
        for method, url in (
            ("POST", MESSAGES_URL),
            ("DELETE", message),
            ("GET", message + "/attachments/1"),
        ):
            assert client.request(method, url, headers=mine).status_code == 403
        assert (
            client.get(
                MESSAGES_URL,
                params={"q": q, "maxResults": 20},
                headers=headers(google, scopes=(DRIVE_READONLY,)),
            ).status_code
            == 403
        )
        google.revoke_grants_of(WORKSPACE_ACCOUNT)
        assert (
            client.get(MESSAGES_URL, params={"q": q, "maxResults": 20}, headers=mine).status_code
            == 401
        )
    assert len(gmail.requests) == 7
