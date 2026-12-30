"""What a result took from the mail, the calendar and an external tool, once the Mission is over
(spec 044, T015; plan P11; FR-12, FR-14): the history says what kind of source it is, never which
one, and a source is read again at Google with the rights of the moment, by its author only."""

import json
from typing import Any

import pytest

from app.api import mission_runs
from tests.api.analyst import data_of
from tests.api.missions import code
from tests.api.services import CALENDAR, TOOL, YES, ServiceDesk
from tests.api.test_calendar_connection import CONNECTION as CALENDAR_CONNECTION
from tests.api.test_mail_connection import CONNECTION as MAIL_CONNECTION
from tests.factories import World
from tests.fakes.google import FakeGoogle


@pytest.fixture
def desk(drive_world: World, fake_google: FakeGoogle, monkeypatch: Any) -> ServiceDesk:
    monkeypatch.setattr(mission_runs, "SENDING_POLL", 0.02)
    return ServiceDesk(drive_world, fake_google)


def last_answer(desk: ServiceDesk, client: Any = None) -> dict[str, Any]:
    """That of the last Mission, in the history."""
    path = f"/api/conversations/{desk.row['conversation_id']}"
    response = (client or desk.carole).get(path)
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()["exchanges"][-1]["answer"]
    return found


def source_path(desk: ServiceDesk, n: int = 1) -> str:
    return f"/api/missions/{desk.row['id']}/sources/{n}"


def test_an_email_in_the_history_and_opened_again(desk: ServiceDesk) -> None:
    desk.open_mail("Relance Durand")
    final = data_of(desk.play(YES), "final")
    item = final["outside"]["items"][0]
    shown = last_answer(desk)
    assert shown["text"] == final["text"]
    assert shown["outside"]["items"] == [
        {"n": one["n"], "source": "mail", "item_id": item["item_id"], "email": None, "event": None}
        for one in final["outside"]["items"]
    ]  # one email, whatever is cited of it
    assert "Relance Durand" not in json.dumps(shown["outside"], ensure_ascii=False)

    opened = desk.carole.get(source_path(desk, item["n"])).json()
    assert (opened["status"], opened["event"]) == ("available", None)
    assert opened["email"]["subject"] == "Relance Durand"
    assert "Objet : Relance Durand" in opened["email"]["text"]
    assert "private-id-" not in json.dumps(opened)


def test_an_event_opened_again_and_an_extract_of_a_tool(desk: ServiceDesk) -> None:
    desk.open_calendar("Point Acme")
    desk.open_server()
    desk.tasks = CALENDAR
    final = data_of(desk.play(YES), "final")
    item = final["outside"]["items"][0]
    opened = desk.carole.get(source_path(desk, item["n"])).json()
    assert (opened["status"], opened["event"]["title"]) == ("available", "Point Acme")
    assert "rawid" not in json.dumps(opened)

    desk.tasks = TOOL
    final = data_of(desk.play(), "final")
    assert last_answer(desk)["outside"]["tools"] == final["outside"]["tools"]
    # What a tool answered is in the history already: there is nothing to open.
    n = final["outside"]["tools"][0]["n"]
    assert code(desk.carole.get(source_path(desk, n))) == (404, "conversation_not_found")


@pytest.mark.parametrize("lost", ["connection", "setting", "deleted"])
def test_a_source_out_of_reach_says_nothing_more(desk: ServiceDesk, lost: str) -> None:
    desk.open_mail("Relance Durand")
    data_of(desk.play(YES), "final")
    if lost == "connection":
        assert desk.carole.delete(MAIL_CONNECTION).status_code == 204
    elif lost == "setting":
        desk.set_mail("off")
    else:
        desk.google.gmail.remove(
            desk.world.google_account(desk.world.carole),
            f"private-id-{desk.world.carole.email[:3]}-0",
        )
    response = desk.carole.get(source_path(desk))
    assert response.json() == {"status": "unavailable", "email": None, "event": None}
    # The text of the result is the person's own, and stays.
    assert last_answer(desk)["status"] == "shown"


def test_an_event_once_the_calendar_is_disconnected(desk: ServiceDesk) -> None:
    desk.open_calendar("Point Acme")
    desk.tasks = CALENDAR
    data_of(desk.play(YES), "final")
    assert desk.carole.delete(CALENDAR_CONNECTION).status_code == 204
    assert desk.carole.get(source_path(desk)).json()["status"] == "unavailable"


def test_the_source_of_a_mission_is_its_authors(desk: ServiceDesk) -> None:
    """The mail of Eve is authorized too: it changes nothing. A number that is not there, a Mission
    of someone else and one of another organization answer the same."""
    desk.open_mail("Relance Durand")
    desk.open_mail("Boîte d'Eve", person=desk.world.eve)
    data_of(desk.play(YES), "final")
    path = source_path(desk)
    read = list(desk.emails_read)
    globex = desk.world.client_as(desk.world.gina, desk.world.globex)
    for client in (desk.browser(desk.world.eve), desk.alice, globex):
        refused = client.get(path)
        assert refused.status_code == 404
        assert "Durand" not in refused.text
    assert code(desk.carole.get(source_path(desk, 99))) == (404, "conversation_not_found")
    assert desk.emails_read == read
