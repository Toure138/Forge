"""The text of an event (spec 029, T006, AC-5)."""

from datetime import UTC, date, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.drive.calendar import event_of
from app.drive.event_text import MAX_EVENT_CHARACTERS, event_text
from tests.fakes.calendar import FakeEvent

PARIS = ZoneInfo("Europe/Paris")
START = datetime(2026, 12, 31, 14, 0, tzinfo=PARIS)


def read(event: FakeEvent, item=None):
    parsed = event_of(event.response(PARIS))
    assert parsed is not None
    return event_text(parsed, item or uuid4())


def test_every_field_without_html() -> None:
    text = read(
        FakeEvent(
            "a",
            START,
            summary="Comité",
            location="Salle 4",
            organizer={"displayName": "Alice", "email": "alice@example.test"},
            attendees=(
                {"displayName": "Bob", "email": "bob@example.test", "responseStatus": "accepted"},
                {"email": "eve@example.test", "responseStatus": "needsAction", "optional": True},
                {"displayName": "Salle 4", "resource": True, "responseStatus": "accepted"},
            ),
            description='<p>Ordre du jour</p><a href="https://x.test">lien</a><script>x()</script>',
            extra={
                "attendeesOmitted": True,
                "hangoutLink": "https://meet.test/secret",
                "attachments": [{"fileUrl": "https://drive.test/secret"}],
            },
        )
    )
    heading, people, description = (p.text for p in text.passages)
    assert heading == (
        "Titre : Comité\nDébut : 2026-12-31 à 14:00 (UTC+01:00)\nFin : 2026-12-31 à 15:00\n"
        "Lieu : Salle 4\nOrganisateur : Alice <alice@example.test>"
    )
    assert people == (
        "Participants :\n- Bob <bob@example.test> : accepté\n"
        "- eve@example.test : sans réponse, facultatif\n- Salle 4 : accepté, salle ou matériel\n"
        "- (liste incomplète)"
    )
    assert description == "Description :\nOrdre du jour\nlien"
    assert text.complete and text.name == "Comité"
    assert "secret" not in str(text)


def test_whole_days_and_no_title() -> None:
    one = read(FakeEvent("a", date(2026, 12, 31), summary=None))
    assert one.name == "(sans titre)"
    assert "Date : 2026-12-31, toute la journée" in one.passages[0].text
    assert one.passages[1].text == "Participants : aucun"
    two = read(FakeEvent("a", date(2026, 12, 31), end=date(2027, 1, 2)))
    assert "Du 2026-12-31 au 2027-01-01, toute la journée" in two.passages[0].text


def test_a_long_event_is_read_in_part() -> None:
    text = read(FakeEvent("a", START, description="mot " * 10_000))
    assert sum(len(p.text) for p in text.passages) == MAX_EVENT_CHARACTERS
    assert not text.complete


def test_a_passage_is_known_by_its_text() -> None:
    item = uuid4()
    first = read(FakeEvent("a", START, description="avant"), item)
    again = read(FakeEvent("a", START.astimezone(UTC), description="avant"), item)
    after = read(FakeEvent("a", START, description="après"), item)
    assert [p.chunk_id for p in first.passages] == [p.chunk_id for p in again.passages]
    assert [p.chunk_id for p in first.passages][:2] == [p.chunk_id for p in after.passages][:2]
    assert first.passages[2].chunk_id != after.passages[2].chunk_id
