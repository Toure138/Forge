"""The dates of a regular task (spec 063, plan « Serveur »). Pure: no clock, no database, no model.

`next_after` counts in the time zone of the person: 8 o'clock stays 8 o'clock when the clocks
change. `read` finds in a request the rhythm that it says, in French or in English; what it does
not say takes a default, that the person sees and changes before they agree. Whether the request
asks for something regular at all is not decided here: « the rent of each month » holds one too.
"""

import calendar
import re
import unicodedata
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from app.schemas.regular_tasks import Cadence, Rhythm, Schedule

DEFAULT_MINUTE: Final = 8 * 60
EVENING: Final = 18 * 60
NOON: Final = 12 * 60
# Longer than any rhythm: a date is always found within it.
_LOOKED_AHEAD: Final = 62


def next_after(schedule: Schedule, now: datetime) -> datetime:
    """The first date strictly after `now`, in UTC."""
    zone = schedule.zone
    day = now.astimezone(zone).date()
    for n in range(_LOOKED_AHEAD):
        one = day + timedelta(days=n)
        if _falls_on(schedule, one):
            at = _at(one, schedule.at_minute, zone)
            if at > now:
                return at
    raise AssertionError("every rhythm has a date within two months")


def _falls_on(rhythm: Rhythm, day: date) -> bool:
    match rhythm.cadence:
        case "daily":
            return True
        case "weekdays":
            return day.weekday() < 5
        case "weekly":
            return day.weekday() == rhythm.weekday
        case "monthly":
            assert rhythm.month_day is not None  # by the schema
            last = calendar.monthrange(day.year, day.month)[1]
            return day.day == min(rhythm.month_day, last)


def _at(day: date, minute: int, zone: ZoneInfo) -> datetime:
    """An hour that the change of the clocks skips becomes the one after it; one that it repeats,
    the first of the two."""
    local = datetime.combine(day, time(minute // 60, minute % 60), zone)
    return local.astimezone(UTC)


# --- what a request says ---

_DAYS: Final[Mapping[str, int]] = {
    name: n
    for n, names in enumerate(
        (
            ("lundi", "monday"),
            ("mardi", "tuesday"),
            ("mercredi", "wednesday"),
            ("jeudi", "thursday"),
            ("vendredi", "friday"),
            ("samedi", "saturday"),
            ("dimanche", "sunday"),
        )
    )
    for name in names
}
_DAY: Final = "|".join(_DAYS)
_EACH: Final = r"(?:chaque|tous les|toutes les|every|each)"
_WEEKDAYS: Final = re.compile(
    rf"\b(?:{_EACH} jours? (?:ouvres?|ouvrables?|de (?:la )?semaine)"
    r"|du lundi au vendredi|(?:every|each) (?:weekday|working day)|on weekdays"
    r"|(?:from )?monday (?:to|through) friday)\b"
)
_WEEKLY: Final = re.compile(
    rf"\b(?:{_EACH} (?:debuts? de |fins? de |end of |start of (?:the )?)?(?:semaines?|weeks?)"
    rf"|hebdomadaires?|hebdomadairement|weekly|{_EACH} ({_DAY})s?|(?:le|on) ({_DAY})s)\b"
)
_MONTHLY: Final = re.compile(
    rf"\b(?:{_EACH} (?:debuts? de |fins? de |end of |start of (?:the )?)?(?:mois|months?)"
    r"|mensuel(?:le)?s?|mensuellement|monthly|(?:du|of (?:the|each|every)) (?:mois|month))\b"
)
_DAILY: Final = re.compile(
    rf"\b(?:{_EACH} (?:jours?|matins?|midis?|soirs?|days?|mornings?|evenings?|nights?)"
    r"|quotidien(?:ne)?s?|quotidiennement|daily)\b"
)
_NAMED_DAY: Final = re.compile(rf"\b({_DAY})s?\b")
_MONTH_DAY: Final = re.compile(
    r"\b(?:le|the) (\d{1,2}|premier|first)(?:er|st|nd|rd|th)?\b(?! ?(?:h|am|pm|heures?)\b)"
)
_END_OF_MONTH: Final = re.compile(
    r"\b(?:fins? (?:de|du) (?:chaque )?mois|dernier jour du mois|end of (?:the|each|every) month"
    r"|last day of (?:the|each|every) month)\b"
)
_CLOCK: Final = re.compile(
    r"\b(\d{1,2}) ?(?:h|heures?)(?: ?([0-5]\d))?\b|\b(\d{1,2}):([0-5]\d)(?: ?(am|pm))?\b"
    r"|\b(\d{1,2}) ?(am|pm)\b"
)
_NOON: Final = re.compile(r"\b(?:midis?|noon)\b")
_EVENING: Final = re.compile(r"\b(?:soirs?|evenings?)\b")


def read(text: str) -> Rhythm | None:
    """The rhythm that `text` says, or None. After a correction, the last one said of each thing:
    « chaque lundi », then « plutôt à 9 h »."""
    said = _plain(text)
    cadence = _cadence(said)
    if cadence is None:
        return None
    return Rhythm(
        cadence=cadence,
        weekday=_weekday(said) if cadence == "weekly" else None,
        month_day=_month_day(said) if cadence == "monthly" else None,
        at_minute=_minute(said),
    )


def read_or_weekly(text: str) -> Rhythm:
    """What the plan proposes when something regular is asked without a rhythm that is known."""
    return read(text) or Rhythm(cadence="weekly", weekday=0, at_minute=_minute(_plain(text)))


def _plain(text: str) -> str:
    bare = unicodedata.normalize("NFD", text.lower())
    kept = "".join(c for c in bare if not unicodedata.combining(c))
    return " ".join(kept.replace("\N{RIGHT SINGLE QUOTATION MARK}", "'").split())


def _cadence(said: str) -> Cadence | None:
    """The one that is said last; « chaque jour ouvré » is not « chaque jour »."""
    found: list[tuple[int, int, Cadence]] = []
    patterns: tuple[tuple[re.Pattern[str], Cadence], ...] = (
        (_DAILY, "daily"),
        (_WEEKLY, "weekly"),
        (_MONTHLY, "monthly"),
        (_WEEKDAYS, "weekdays"),
    )
    for rank, (pattern, cadence) in enumerate(patterns):
        found += [(match.start(), rank, cadence) for match in pattern.finditer(said)]
    return max(found)[2] if found else None


def _weekday(said: str) -> int:
    days = _NAMED_DAY.findall(said)
    if days:
        return _DAYS[days[-1]]
    return 4 if re.search(r"\b(?:fins? de|end of)\b", said) else 0


def _month_day(said: str) -> int:
    if _END_OF_MONTH.search(said):
        return 31
    days = [1 if day in ("premier", "first") else int(day) for day in _MONTH_DAY.findall(said)]
    days = [day for day in days if 1 <= day <= 31]
    return days[-1] if days else 1


def _minute(said: str) -> int:
    for match in reversed(list(_CLOCK.finditer(said))):
        french, french_minute, hour, minute, half, short, short_half = match.groups()
        hours, minutes = int(french or hour or short), int(french_minute or minute or 0)
        moment = half or short_half
        if moment is not None:
            if not 1 <= hours <= 12:
                continue
            hours = hours % 12 + (12 if moment == "pm" else 0)
        if hours < 24:
            return hours * 60 + minutes
    if _NOON.search(said):
        return NOON
    return EVENING if _EVENING.search(said) else DEFAULT_MINUTE
