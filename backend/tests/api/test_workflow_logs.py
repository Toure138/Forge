"""What the runs of a workflow leave behind them, in the journal, in the logs and in the database,
whatever their end (spec 018, T025; plan « Journal »; FR-34, FR-35; AC-24)."""

import logging
from datetime import timedelta
from typing import Any

import httpx
import pytest
from langchain_core.exceptions import ModelAPIError
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks import limits
from app.agents.workflow import prompts
from app.api import workflow_streams
from app.db import tables
from tests.agents.bench import MAX_TOKENS, sent
from tests.agents.test_workflow_graph import writer
from tests.api.analyst import data_of, events_of
from tests.api.spending import USAGE
from tests.api.test_analyst_logs import assert_no_content, failure, words_in
from tests.api.test_workflow_approval import approve as approve_run
from tests.api.test_workflow_departures import depart
from tests.api.test_workflows import body
from tests.api.workflow import RUNS, WORKFLOWS, Office, entry, usage
from tests.conftest import MIGRATION_TOOL_TABLES, live_row_counts, read_every_context, unseen_rows
from tests.factories import Block, Workflow, World
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import approve, read, search, write

# One invented word per text: ASCII, and never what a hexadecimal identifier could hold.
WORDS = {
    "name": "Zanzibar",
    "description": "Quokka",
    "step": "Wombat",
    "question": "Xylophone",
    "instructions": "Bandonion",
    "search": "Numbat",
    "message": "Kookaburra",
    "answer": "Axolotl",
    "document": "Pangolin",
    "heading": "Tamanoir",
    "passage": "Cormoran",
    "note": "Ocelot",
    "result": "Marabout",
    "draft": "Marsouin",  # what is taken out of a text before it is shown
    "secret": "Zibeline",  # in the exception of the provider, with all the others
}
QUOTED = " / ".join(WORDS.values())

QUESTION = {"text": f"Quel {WORDS['question']} ?", "kind": "long"}
NAMED = {"name": f"Etape {WORDS['step']}"}
TOLD = NAMED | {"instructions": f"Un tableau du {WORDS['instructions']}."}
STEPS = [
    {"block": "ask", **NAMED, "questions": [QUESTION]},
    search(text=f"contrat {WORDS['search']}", **NAMED),
    read(**TOLD),
    write(**TOLD),
    approve(message=f"Voyez le {WORDS['message']}", **NAMED),
    write(**TOLD),
]


class Story:
    """The workflows of Eve, and one run for each way a run can end (`tell`)."""

    def __init__(self, world: World, patch: pytest.MonkeyPatch) -> None:
        self.world, self.office, self.patch = world, Office(world), patch
        block = Block(f"contrat du {WORDS['passage']}", (WORDS["heading"],))
        world.indexed_document(world.contrats, [block], name=f"{WORDS['document']}.pdf")
        self.empty = world.kb("Vide", world.acme, members={world.eve: "owner"})
        self.ending = ""
        self.models = FakeModels(default=self.reply, usage=USAGE)
        self.eve = self.office.client(self.models)
        self.run_ids: list[str] = []

    def reply(self, messages: list[BaseMessage]) -> AIMessage | str:
        text = writer(messages)
        if messages[0].content == prompts.READ_PROMPT:
            return "\n".join(f"Relevé : {WORDS['note']} {line}" for line in text.splitlines())
        again = str(messages[1].content).startswith("<previous_text>")
        if self.ending == "stopped":
            (run,) = [run for run in self.office.runs() if run["status"] == "running"]
            path = f"{RUNS}/{run['id']}/stop"
            assert self.office.client().post(path).status_code == 204
        if self.ending == ("last writing failed" if again else "failed"):
            raise failure(ModelAPIError if again else RuntimeError, QUOTED)
        whole = f"{WORDS['result']} : {text}\nPuis {WORDS['draft']}"  # its last line is cut
        return AIMessage(whole, response_metadata=MAX_TOKENS)

    def saved(self, response: httpx.Response) -> Workflow:
        found = response.json()
        return Workflow(found["id"], self.world.acme, self.world.eve, found["name"])

    def launch(self, workflow: Workflow, ending: str, last: str) -> dict[str, Any]:
        """A run up to its approval, or to its end: its `last` event."""
        self.ending = ending
        answers = [f"Pour l'{WORDS['answer']}"]
        events = events_of(self.office.launch(self.eve, workflow, answers))
        self.run_ids.append(data_of(events, "metadata")["run_id"])
        return data_of(events, last)

    def approved(self, shown: dict[str, Any]) -> dict[str, Any]:
        return data_of(events_of(approve_run(self.eve, shown)), "final")

    def tell(self) -> tuple[Workflow, Workflow]:
        world, bases = self.world, (self.world.contrats, self.empty)
        words = {"name": f"Suivi {WORDS['name']}", "description": f"Le {WORDS['description']}"}
        sent_first = [body(base, steps=STEPS, **words) for base in bases]
        main, other = [self.saved(self.eve.post(WORKFLOWS, json=b)) for b in sent_first]
        changed = sent_first[1] | {"description": f"Un autre {WORDS['description']}"}
        assert self.eve.put(f"{WORKFLOWS}/{other.id}", json=changed).status_code == 200

        final = self.approved(self.launch(main, "completed", "approval"))
        assert WORDS["result"] in final["text"] and WORDS["draft"] not in final["text"]
        assert self.launch(other, "empty", "final")["outcome"] == "no_documents"
        assert self.eve.delete(f"{WORKFLOWS}/{other.id}").status_code == 204
        shown = self.launch(main, "refused", "approval")
        assert self.eve.post(f"{RUNS}/{shown['run_id']}/refuse").status_code == 204
        assert self.launch(main, "stopped", "error")["code"] == "run_stopped"
        assert self.launch(main, "failed", "error")["code"] == "agent_error"
        final = self.approved(self.launch(main, "last writing failed", "approval"))
        assert (final["failed_step"], final["incomplete"]) == (5, True)

        async def lost(stream: Any) -> str:
            return "agent_error"

        with self.patch.context() as patch:  # the server is gone before it writes the end
            patch.setattr(workflow_streams._Stream, "_end", lost)
            self.launch(main, "failed", "error")
        assert [run["status"] for run in self.office.runs()].count("running") == 1
        world.clock.advance(minutes=7)  # the lease of six minutes is over
        self.launch(main, "expired", "approval")
        world.clock.advance(hours=25)
        world.renew_sessions()
        self.eve = self.office.client(self.models)
        (mine,) = self.eve.get(WORKFLOWS).json()
        assert mine["waiting_runs"] == []
        self.launch(main, "left", "approval")
        assert depart(world, "remove").status_code == 204
        return main, other


RUN = {
    *(
        "outcome",
        "target_id",
        "user_id",
        "run_id",
        "model_id",
        "provider",
        "blocks",
        "result",
        "source",
    ),
    *("limits", "approvals", "model_calls", "input_tokens", "output_tokens", "cost_micros"),
}


def test_every_end_is_logged_without_content(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-24 (FR-34, FR-35): a creation, a change, a deletion, and one entry for each run, whatever
    its end, with exactly the fields of the plan « Journal ». No log of any kind, at DEBUG, holds a
    text of the story, not even when the exception of the provider quotes them all. Then every row
    of every table is read, and none is missed: the texts of the workflow are in the workflow and in
    its runs, those of the document where it was indexed; no answer, note, draft nor result is kept
    once the runs are over."""
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    world = kb_world
    caplog.set_level(logging.DEBUG)
    # SQLAlchemy sets its own logger to WARNING: its statements are captured only if enabled.
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    story = Story(world, monkeypatch)
    main, other = story.tell()
    office = story.office
    # What the model was given: these texts went through the application.
    given = words_in("".join(map(sent, story.models.received)), WORDS)
    assert given == {*WORDS} - {"name", "description", "search", "message", "draft", "secret"}

    size = {"step_count": 6, "knowledge_base_count": 1}
    changes = [
        (e["actor_user_id"], e["action"], e["target_id"], e["details"])
        for e in world.audit(world.acme)
        if e["action"].startswith("workflow.") and e["action"] != "workflow.run"
    ]
    assert changes == [
        (world.eve.id, "workflow.created", str(main.id), size),
        (world.eve.id, "workflow.created", str(other.id), size),
        (world.eve.id, "workflow.updated", str(other.id), {"fields": "description"} | size),
        (world.eve.id, "workflow.deleted", str(other.id), size | {"by_administrator": False}),
        (world.alice.id, "workflow.ownerless", str(main.id), {"user_id": str(world.eve.id)}),
    ]
    runs = office.journal()
    reason, failed = {"reason"}, {"failed_step"}
    assert [(run["outcome"], run["result"], run.get("reason"), {*run} - RUN) for run in runs] == [
        ("success", "completed", None, set()),
        ("success", "empty", None, set()),
        ("success", "refused", None, set()),
        ("error", "stopped", None, set()),
        ("error", "failed", "agent_error", reason | failed),
        ("success", "completed", None, failed),
        ("error", "interrupted", None, set()),
        ("error", "expired", None, set()),
        ("error", "stopped", "member_left", reason),
    ]
    assert all(run.keys() >= RUN for run in runs)
    assert [run["run_id"] for run in runs] == story.run_ids  # one entry each, in order
    assert runs[0] == entry(office, main, story.run_ids[0], "completed", approvals=1, **usage(3))
    assert [run["approvals"] for run in runs] == [1, 0, 0, 0, 0, 1, 0, 0, 0]
    assert [run.get("failed_step") for run in runs] == [None] * 4 + [3, 5] + [None] * 3
    authors = [e["actor_user_id"] for e in world.audit(world.acme) if e["action"] == "workflow.run"]
    assert authors == [world.eve.id] * 8 + [world.alice.id]
    loggers = {record.name for record in caplog.records}
    assert {"forge.agents", "sqlalchemy.engine.Engine"} <= loggers
    assert_no_content(world, caplog, WORDS)

    world.close()  # the applications' sessions end: Postgres's counts are final
    contexts = [
        (person.id, person.email, organization_id)
        for person in world.people.values()
        for organization_id in (None, *world.organizations.values())
    ]
    found = read_every_context(contexts)
    live = live_row_counts(world.conn)
    assert set(found) == set(tables.metadata.tables) == set(live) - MIGRATION_TOOL_TABLES
    assert {k: v for k, v in unseen_rows(found, live).items() if k in found} == {}
    kept: dict[str, set[str]] = {kind: set() for kind in WORDS}
    for table, texts in found.items():
        for kind in words_in("\n".join(texts.values()), WORDS):
            kept[kind].add(table)
    launched = ("step", "question", "instructions", "search", "message")
    assert kept == {
        **{kind: {"workflows"} for kind in ("name", "description")},
        **{kind: {"workflows", "workflow_runs"} for kind in launched},
        "document": {"documents", "chunks"},  # `search_vector`: the words of the name (spec 007)
        "passage": {"chunks"},
        # The address of a source is part of its reference (FR-34; spec 004, FR-62).
        "heading": {"chunks", "workflow_runs"},
        **{kind: set() for kind in ("answer", "note", "result", "draft", "secret")},
    }


def test_sharing_is_logged_without_content(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-19 (spec 020, FR-20): Carole shares her workflow and takes it back, by name then with the
    organization; Bob gives it to Eve, then to himself, and is removed; Alice deletes it. A run of
    Eve waits each time. Each fact is audited with its author, each run ended so in the name of Eve
    and by nobody, and so are the refusals. No log of any kind, at DEBUG, nor the audit log, holds a
    text of the workflow, of its base, of its document, an answer nor a result."""
    words = WORDS | {"base": "Potamochère"}
    world, office = kb_world, Office(kb_world)
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    base = world.kb(words["base"], world.acme, members={world.carole: "owner", world.eve: "reader"})
    block = Block(f"contrat du {WORDS['passage']}", (WORDS["heading"],))
    world.indexed_document(base, [block], name=f"{WORDS['document']}.pdf")

    def reply(messages: list[BaseMessage]) -> str:
        kind = "note" if messages[0].content == prompts.READ_PROMPT else "result"
        return "\n".join(f"{WORDS[kind]} {line}" for line in writer(messages).splitlines())

    models = FakeModels(default=reply, usage=USAGE)
    alice, bob, carole = (
        world.client_as(person, world.acme) for person in (world.alice, world.bob, world.carole)
    )
    eve = office.client(models)
    texts = {"name": f"Suivi {WORDS['name']}", "description": f"Le {WORDS['description']}"}
    made = carole.post(WORKFLOWS, json=body(base, steps=STEPS, **texts))
    workflow = Workflow(made.json()["id"], world.acme, world.carole, made.json()["name"])
    path = f"{WORKFLOWS}/{workflow.id}"
    run_ids: list[str] = []

    def waits() -> None:
        events = events_of(office.launch(eve, workflow, [f"Pour l'{WORDS['answer']}"]))
        shown = data_of(events, "approval")
        assert WORDS["result"] in shown["approval"]["text"]
        run_ids.append(shown["run_id"])

    def done(answer: httpx.Response) -> None:
        assert answer.is_success, answer.text

    def share(owner: Any) -> None:
        done(owner.post(f"{path}/shares", json={"email": world.eve.email}))

    def give(person: Any) -> None:
        done(bob.put(f"{path}/owner", json={"user_id": str(person.id)}))

    assert eve.get(path).status_code == 404  # on the log of the platform only
    share(carole)
    assert eve.get(path).status_code == 403
    assert eve.get(f"{WORKFLOWS}/administration").status_code == 403
    waits()
    done(carole.delete(f"{path}/shares/{world.eve.id}"))
    done(carole.put(f"{path}/sharing", json={"shared_with_organization": True}))
    waits()
    done(carole.put(f"{path}/sharing", json={"shared_with_organization": False}))
    share(carole)
    waits()
    give(world.eve)
    give(world.bob)  # her run, that went on, ends here
    share(bob)
    waits()
    done(alice.delete(f"/api/organization/members/{world.bob.id}"))
    assert [str(run["id"]) for run in office.runs() if run["status"] == "waiting"] == run_ids[-1:]
    done(alice.delete(path))

    ids = {key: str(person.id) for key, person in world.people.items()}
    by_name, everyone = {"scope": "person", "user_id": ids["eve"]}, {"scope": "organization"}
    ended = {"user_id": ids["eve"], "result": "stopped", "reason": "access_lost"}
    size = {"step_count": 6, "knowledge_base_count": 1}
    expected: list[tuple[str | None, str, dict[str, Any]]] = [
        ("carole", "workflow.created", size),
        ("carole", "workflow.shared", by_name),
        ("eve", "permission.denied", {"permission": "workflow:manage"}),
        ("eve", "permission.denied", {"permission": "workflows:administer"}),
        ("carole", "workflow.unshared", by_name),
        (None, "workflow.run", ended),
        ("carole", "workflow.shared", everyone),
        ("carole", "workflow.unshared", everyone),
        (None, "workflow.run", ended),
        ("carole", "workflow.shared", by_name),
        ("bob", "workflow.owner_changed", {"from_user_id": ids["carole"], "user_id": ids["eve"]}),
        ("bob", "workflow.unshared", by_name | {"reason": "became_owner"}),
        ("bob", "workflow.owner_changed", {"from_user_id": ids["eve"], "user_id": ids["bob"]}),
        ("bob", "workflow.admin_access", {"user_id": ids["bob"]}),
        (None, "workflow.run", ended),
        ("bob", "workflow.shared", by_name),
        ("alice", "workflow.ownerless", {"user_id": ids["bob"]}),
        ("alice", "workflow.deleted", size | {"by_administrator": True}),
        (None, "workflow.run", ended),
    ]
    keys = {person.id: key for key, person in world.people.items()}
    entries = [
        e
        for e in world.audit(world.acme)
        if e["action"].startswith("workflow.") or e["action"] == "permission.denied"
    ]
    told = [
        (
            keys.get(e["actor_user_id"]),
            e["action"],
            {k: v for k, v in e["details"].items() if k in ended}
            if e["action"] == "workflow.run"
            else e["details"],
        )
        for e in entries
    ]

    def order(entry: tuple[str | None, str, dict[str, Any]]) -> str:
        return repr((*entry[:2], sorted(entry[2].items())))

    assert sorted(told, key=order) == sorted(expected, key=order)
    in_order = [entry for entry in told if entry[1] != "workflow.run"]
    assert in_order == [entry for entry in expected if entry[1] != "workflow.run"]
    runs = [e for e in entries if e["action"] == "workflow.run"]
    assert [e["details"]["run_id"] for e in runs] == run_ids  # one entry each
    assert all({*e["details"]} == RUN - {"outcome", "target_id"} | {"reason"} for e in runs)
    assert {e["target_id"] for e in entries} == {str(workflow.id), str(world.acme)}

    given = words_in("".join(map(sent, models.received)), words)
    assert {"instructions", "answer", "passage", "document"} <= given
    assert {"forge.security", "sqlalchemy.engine.Engine"} <= {r.name for r in caplog.records}
    assert_no_content(world, caplog, words)
