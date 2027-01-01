"""The dates of a regular task, and what a request says of them (spec 063, AC-1, AC-2)."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.regular.schedule import next_after, read, read_or_weekly
from app.schemas.regular_tasks import Rhythm, Schedule

PARIS = ZoneInfo("Europe/Paris")
# A Friday, 1 January 2027, at 10 in Paris.
NOW = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)


def schedule(cadence: str, at: int = 8 * 60, zone: str = "Europe/Paris", **day: int) -> Schedule:
    return Schedule.model_validate({"cadence": cadence, "at_minute": at, "timezone": zone, **day})


@pytest.mark.parametrize(
    ("one", "expected"),
    [
        (schedule("daily"), datetime(2027, 1, 2, 8, 0)),
        (schedule("daily", 11 * 60), datetime(2027, 1, 1, 11, 0)),
        (schedule("daily", 10 * 60), datetime(2027, 1, 2, 10, 0)),  # strictly after
        (schedule("weekdays"), datetime(2027, 1, 4, 8, 0)),
        (schedule("weekly", weekday=0), datetime(2027, 1, 4, 8, 0)),
        (schedule("weekly", weekday=4), datetime(2027, 1, 8, 8, 0)),
        (schedule("monthly", month_day=1), datetime(2027, 2, 1, 8, 0)),
        (schedule("monthly", month_day=31), datetime(2027, 1, 31, 8, 0)),
    ],
)
def test_the_next_date(one: Schedule, expected: datetime) -> None:
    assert next_after(one, NOW) == expected.replace(tzinfo=PARIS)


def test_a_short_month_ends_earlier() -> None:
    after = datetime(2027, 2, 1, tzinfo=UTC)
    found = next_after(schedule("monthly", month_day=31), after)
    assert found.astimezone(PARIS).date().isoformat() == "2027-02-28"


@pytest.mark.parametrize(
    "day", [datetime(2027, 3, 27, tzinfo=UTC), datetime(2027, 10, 30, tzinfo=UTC)]
)
def test_the_hour_stays_when_the_clocks_change(day: datetime) -> None:
    at = day
    for _ in range(4):
        at = next_after(schedule("daily"), at)
        assert at.astimezone(PARIS).hour == 8


def test_an_hour_that_does_not_exist_is_still_a_date() -> None:
    # 28 March 2027: 2:30 does not exist in Paris.
    before = datetime(2027, 3, 27, 12, 0, tzinfo=UTC)
    found = next_after(schedule("daily", 150), before)
    assert timedelta() < found - before < timedelta(days=1)
    assert next_after(schedule("daily", 150), found) > found


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Chaque lundi, fais-moi le point des ventes", ("weekly", 0, None, 480)),
        ("Tous les vendredis à 17h30, résume les contrats", ("weekly", 4, None, 1050)),
        ("Toutes les semaines, le mardi, compare les prix", ("weekly", 1, None, 480)),
        ("le point hebdomadaire des ventes", ("weekly", 0, None, 480)),
        ("Chaque fin de semaine, fais le bilan", ("weekly", 4, None, 480)),
        ("Chaque matin, liste les impayés", ("daily", None, None, 480)),
        ("Tous les soirs, le total du jour", ("daily", None, None, 1080)),
        ("Chaque jour à midi", ("daily", None, None, 720)),
        ("Chaque jour ouvré à 9 h", ("weekdays", None, None, 540)),
        ("du lundi au vendredi à 7 heures", ("weekdays", None, None, 420)),
        ("Tous les mois, le 15, fais le bilan", ("monthly", None, 15, 480)),
        ("Le 1er de chaque mois à 9 h", ("monthly", None, 1, 540)),
        ("À la fin de chaque mois", ("monthly", None, 31, 480)),
        ("Every Monday at 9:30 am, sum up the sales", ("weekly", 0, None, 570)),
        ("every month on the 3rd", ("monthly", None, 3, 480)),
        ("every weekday at 6 pm", ("weekdays", None, None, 1080)),
        # A correction comes after what it corrects.
        ("Chaque lundi, le point des ventes\n\nplutôt à 9 h", ("weekly", 0, None, 540)),
        ("Chaque lundi, le point\n\nnon, tous les jours", ("daily", None, None, 480)),
        ("Chaque lundi, le point\n\nplutôt le jeudi", ("weekly", 3, None, 480)),
    ],
)
def test_what_a_request_says(text: str, expected: tuple[str, int | None, int | None, int]) -> None:
    cadence, weekday, month_day, at_minute = expected
    assert read(text) == Rhythm.model_validate(
        {
            "cadence": cadence,
            "weekday": weekday,
            "month_day": month_day,
            "at_minute": at_minute,
        }
    )


@pytest.mark.parametrize("text", ["Fais le point des ventes", "Compare lundi et mardi", "", "99h"])
def test_no_rhythm(text: str) -> None:
    assert read(text) is None
    assert read_or_weekly(text).cadence == "weekly"


@pytest.mark.parametrize(
    "wrong",
    [
        {"cadence": "weekly"},
        {"cadence": "daily", "weekday": 1},
        {"cadence": "monthly"},
        {"cadence": "monthly", "month_day": 32},
        {"cadence": "daily", "timezone": "Europe/Nowhere"},
        {"cadence": "daily", "timezone": "../../etc/passwd"},
        {"cadence": "hourly"},
        {"cadence": "daily", "at_minute": 1440},
    ],
)
def test_a_schedule_that_means_nothing(wrong: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Schedule.model_validate({"at_minute": 480, "timezone": "UTC"} | wrong)
