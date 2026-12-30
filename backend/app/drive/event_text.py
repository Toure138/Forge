"""Pure conversion of an event to the document passages understood by Forge (spec 029, plan P7)."""

import hashlib
from datetime import datetime
from typing import Final
from uuid import UUID, uuid5

from app.drive.calendar import CalendarEvent
from app.drive.plain_text import MAX_PASSAGE_CHARACTERS, NO_BASE, cut, safe_text
from app.services.search import DocumentText, Passage

MAX_EVENT_CHARACTERS: Final = 20_000
NO_TITLE: Final = "(sans titre)"
_RESPONSES: Final = {
    "accepted": "accepté",
    "declined": "refusé",
    "tentative": "peut-être",
    "needsAction": "sans réponse",
}


def event_title(event: CalendarEvent) -> str:
    return safe_text(event.title).strip() or NO_TITLE


def _when(event: CalendarEvent) -> str:
    when = event.when
    if isinstance(event.start, datetime):
        zone = event.start.strftime("%:z")
        return (
            f"Début : {when.start_date} à {when.start_time} (UTC{zone})\n"
            f"Fin : {when.end_date} à {when.end_time}"
        )
    if when.start_date == when.end_date:
        return f"Date : {when.start_date}, toute la journée"
    return f"Du {when.start_date} au {when.end_date}, toute la journée"


def _people(event: CalendarEvent) -> str:
    lines = ["Participants :"]
    for a in event.attendees:
        who = f"{a.name} <{a.email}>" if a.name and a.email else a.name or a.email or "(sans nom)"
        said = [_RESPONSES.get(a.response, "réponse inconnue")]
        said += ["facultatif"] * a.optional + ["salle ou matériel"] * a.resource
        lines.append(f"- {who} : {', '.join(said)}")
    if event.attendees_omitted:
        lines.append("- (liste incomplète)")
    return "\n".join(lines) if len(lines) > 1 else "Participants : aucun"


def event_text(event: CalendarEvent, event_id: UUID) -> DocumentText:
    """The number of a passage depends on its text: once rewritten, an event no longer has the one
    that was cited. `complete` is false as soon as something was left out."""
    title = event_title(event)
    heading = safe_text(
        f"Titre : {title}\n{_when(event)}\nLieu : {event.place or 'non indiqué'}\n"
        f"Organisateur : {event.organizer or 'non indiqué'}"
    )[:MAX_PASSAGE_CHARACTERS]
    rest = [safe_text(_people(event))]
    if event.description:
        rest.append(safe_text(f"Description :\n{event.description}"))
    chunks, left = [heading], MAX_EVENT_CHARACTERS - len(heading)
    for text in rest:
        chunks += cut(text[:left])
        left -= min(left, len(text))
    return DocumentText(
        event_id,
        title,
        len(heading) + sum(map(len, rest)),
        [
            Passage(
                chunk_id=uuid5(event_id, f"{rank}:{hashlib.sha256(chunk.encode()).hexdigest()}"),
                document_id=event_id,
                document_name=title,
                knowledge_base_id=NO_BASE,
                text=chunk,
                heading_path=[],
                page_start=None,
                page_end=None,
                location_kind="none",
                embedding_model="",
                score=0.0,
            )
            for rank, chunk in enumerate(chunks)
        ],
    )
