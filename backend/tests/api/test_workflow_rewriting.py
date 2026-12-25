"""A text taken up by a second « Rédiger », and the last text shown when that one fails (spec 018,
T016; plan « Rédiger », « Pannes »): only known sources, and only with the rights of the moment.

Eve, a Member of Acme, reads « Contrats » and « Guides ». Every text here comes from a document of
each base."""

from collections.abc import Callable
from typing import Any

import pytest
from langchain_core.exceptions import ModelAuthenticationError
from langchain_core.messages import BaseMessage

from tests.agents.test_workflow_graph import writer
from tests.api.analyst import CLAUDE, allow, data_of, events_of, leave
from tests.api.spending import USAGE
from tests.api.workflow import RUNS, Office
from tests.factories import World
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import approve, search, write

INVENTED = "ffffffff"


class Desk:
    """A workflow that writes twice, and what the second writing does (`second`)."""

    def __init__(self, world: World, *, waits: bool = False) -> None:
        self.world, self.office = world, Office(world)
        members = {world.carole: "owner", world.eve: "reader"}
        self.other = world.kb("Guides", world.acme, members=members)
        self.kept = world.indexed_document(world.contrats, ["contrat Acme"], name="Acme.pdf")
        self.lost = world.indexed_document(self.other, ["contrat Globex"], name="Globex.pdf")
        steps = [search(), write(), *([approve()] if waits else []), write()]
        self.workflow = self.office.workflow(steps, world.contrats, self.other)
        self.second: Callable[[], str] = lambda: ""
        self.models = FakeModels(default=self.reply, usage=USAGE)
        self.eve = self.office.client(self.models)

    def reply(self, messages: list[BaseMessage]) -> str:
        return writer(messages) if len(self.models.received) == 1 else self.second()

    def last_event(self) -> tuple[str, dict[str, Any]]:
        events = events_of(self.office.launch(self.eve, self.workflow))
        if events[-2][0] == "approval":
            shown = data_of(events, "approval")
            answer = {"step_index": shown["step_index"]}
            path = f"{RUNS}/{shown['run_id']}/approve"
            events = events_of(self.eve.post(path, json=answer))
        assert events[-1][0] == "done"
        return events[-2]


@pytest.mark.parametrize("waits", [True, False], ids=["approval", "no approval"])
@pytest.mark.parametrize("cited", ["some known", "none known"])
def test_second_writing_keeps_only_known_sources(kb_world: World, waits: bool, cited: str) -> None:
    """AC-13 (FR-4, FR-20): the second text cites a source of the first one, one that it invents,
    and one that Eve can no longer read once it is written: only the first is shown. Without any
    valid source, the usual message replaces the result."""
    desk = Desk(kb_world, waits=waits)
    ids = [document.chunks[0].hex[:8] for document in (desk.kept, desk.lost)]

    def second() -> str:
        given = str(desk.models.received[1][1].content)
        assert all(f"[{known}]" in given for known in ids)  # both were in the first text
        leave(kb_world, desk.other, kb_world.eve)
        known = f"Connu [{ids[0]}]. " if cited == "some known" else ""
        return f"{known}Inventé [{INVENTED}]. Perdu [{ids[1]}]."

    desk.second = second
    name, final = desk.last_event()
    assert (name, len(desk.models.received), final["failed_step"]) == ("final", 2, None)
    assert "Globex" not in repr(final)
    if cited == "some known":
        assert (final["text"], final["outcome"]) == ("Connu [1]. Inventé. Perdu.", "answered")
        assert [c["document_name"] for c in final["citations"]] == ["Acme.pdf"]
    else:
        assert (final["text"], final["outcome"], final["citations"]) == ("", "no_source", [])


def test_code_is_intact_in_the_result(kb_world: World) -> None:
    """Spec 025 (FR-22, AC-13): from one writing to the next, then in the result, the codes and the
    formulas stay as they are, and count in nothing. The reference of a real passage leaves the
    code: its source opens just after. An invented one opens nothing."""
    desk = Desk(kb_world)
    known = desk.kept.chunks[0].hex[:8]
    code = "\\(\\sqrt[3]{x}\\)\n```py\nprix[0] = prix[1]  # [ffffffff]"

    def reply(messages: list[BaseMessage]) -> str:
        if len(desk.models.received) == 2:
            assert f"{code}\n```\n\n[{known}]" in str(messages[1].content)
        return f"{code} [{known}]\n```\nInventé [{INVENTED}]."

    desk.models.default = reply
    name, final = desk.last_event()
    assert (name, len(desk.models.received), final["outcome"]) == ("final", 2, "answered")
    assert final["text"] == f"{code}\n```\n\n[1]\n\nInventé."
    assert [c["document_name"] for c in final["citations"]] == ["Acme.pdf"]


@pytest.mark.parametrize("lost", ["document", "model", "run"])
def test_last_text_is_shown_only_with_the_rights_of_the_moment(kb_world: World, lost: str) -> None:
    """FR-24, FR-28, FR-30: the second writing fails, and meanwhile Eve lost a document that the
    first text relies on, or its model may no longer receive the bases, or she stopped the run.
    Nothing of the first text is shown, and the general message says no more."""
    desk = Desk(kb_world)

    def second() -> str:
        if lost == "document":
            leave(kb_world, desk.other, kb_world.eve)
        elif lost == "model":
            allow(kb_world, CLAUDE)
        else:
            path = f"{RUNS}/{desk.office.run()['id']}/stop"
            assert desk.office.client().post(path).status_code == 204
        raise ModelAuthenticationError("401")

    desk.second = second
    name, told = desk.last_event()
    code = {"document": "access_lost", "model": "model_not_allowed", "run": "run_stopped"}[lost]
    assert (name, told["code"], len(desk.models.received)) == ("error", code, 2)
    assert "Trois mois" not in repr(told) and "Globex" not in repr(told)
    assert desk.office.run()["citations"] == []


def test_limit_reached_by_the_second_writing_is_named(kb_world: World) -> None:
    """FR-22, FR-24: no time is left for the second writing: it is not called, and the first text
    is shown, « incomplete », with the limit and the step."""
    desk = Desk(kb_world)

    def reply(messages: list[BaseMessage]) -> str:
        kb_world.clock.advance(minutes=30)
        return writer(messages)

    desk.models.default = reply
    name, final = desk.last_event()
    assert (name, len(desk.models.received)) == ("final", 1)
    assert final["text"].startswith("Voici. Trois mois [1]")
    assert (final["incomplete"], final["failed_step"], final["limits"]) == (True, 2, ["duration"])
    (logged,) = desk.office.journal()
    assert (logged["failed_step"], logged["limits"]) == (2, "duration")
