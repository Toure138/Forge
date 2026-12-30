from datetime import timedelta

from psycopg.types.json import Jsonb

from tests.agents.test_external_calls import call, response
from tests.api.test_model_rules import GEMINI, set_rules
from tests.api.test_tool_server_admin import INPUT, browser
from tests.api.test_tool_server_choices import opened
from tests.api.test_tool_server_conversations import STREAM, events, metadata
from tests.db.conftest import citation, insert, org_row, set_context
from tests.fakes.mcp_server import FakeMcpServer
from tests.fakes.models import fake_models


def seed_rag(
    world,
    count,
    discarded=(),
    *,
    citations=(),
    answer_text=None,
    bases=(),
    agent_name="rag",
    configured_agent_id=None,
    person=None,
):
    person = person or world.carole
    conv = org_row(
        "conversations",
        world.acme,
        person.id,
        agent_name=agent_name,
        configured_agent_id=configured_agent_id,
        created_at=world.now,
        last_message_at=world.now,
    )
    set_context(world.conn, org=world.acme, user=person.id)
    insert(world.conn, "conversations", conv)
    for base in bases:
        insert(
            world.conn,
            "conversation_knowledge_bases",
            org_row(
                "conversation_knowledge_bases",
                world.acme,
                person.id,
                conversation_id=conv["id"],
                knowledge_base_id=base.id,
            ),
        )
    for n in range(count):
        for role, seq in (("user", n * 2), ("assistant", n * 2 + 1)):
            insert(
                world.conn,
                "conversation_messages",
                org_row(
                    "conversation_messages",
                    world.acme,
                    person.id,
                    conversation_id=conv["id"],
                    role=role,
                    seq=seq,
                    content=answer_text
                    if role == "assistant" and answer_text is not None
                    else f"{role} {n}",
                    outcome=("answered" if citations else "no_source")
                    if role == "assistant"
                    else None,
                    created_at=world.now,
                    discarded=role == "assistant" and n in discarded,
                )
                | {"citations": Jsonb(list(citations) if role == "assistant" else [])},
            )
    world.conn.commit()
    return conv["id"]


def test_pages_of_twenty(world):
    thread = seed_rag(world, 45)
    client = world.client_as(world.carole, world.acme)
    page = client.get(f"/api/conversations/{thread}")
    assert page.status_code == 200
    view = page.json()
    assert [turn["question"] for turn in view["exchanges"]] == [f"user {n}" for n in range(25, 45)]
    assert view["has_older"]
    older = client.get(
        f"/api/conversations/{thread}/exchanges",
        params={
            "before": view["exchanges"][0]["position"],
        },
    ).json()
    assert len(older["exchanges"]) == 20
    last = client.get(
        f"/api/conversations/{thread}/exchanges",
        params={
            "before": older["exchanges"][0]["position"],
        },
    ).json()
    assert len(last["exchanges"]) == 5 and not last["has_older"]


def test_discarded_not_shown(world):
    thread = seed_rag(world, 3, discarded=(1,))
    client = world.client_as(world.carole, world.acme)
    view = client.get(f"/api/conversations/{thread}").json()
    assert [turn["question"] for turn in view["exchanges"]] == ["user 0", "user 2"]


def test_assistant_without_tools_or_partial_text(world):
    fake = FakeMcpServer()
    owner = browser(world, world.alice, fake)
    server = opened(owner, INPUT)
    models = fake_models(
        response(call("search", "read", {"q": "SECRET_ARGUMENT"})), "Visible answer"
    )
    member = browser(world, world.carole, fake, models=models)
    thread = metadata(
        events(member.post(STREAM, json={"message": "Question", "tool_server_id": server["id"]}))
    )["thread_id"]
    result = member.get(f"/api/conversations/{thread}")
    assert result.status_code == 200
    turn = result.json()["exchanges"][0]
    assert turn["answer"]["text"] == "Visible answer"
    assert "SECRET_ARGUMENT" not in result.text
    assert "external_tool_result" not in result.text


def test_hidden_answer_sends_nothing(kb_world):
    world = kb_world
    private = world.kb(
        "Private base", world.acme, members={world.alice: "owner", world.carole: "reader"}
    )
    doc = world.indexed_document(private, ["Private passage"], name="Private document.pdf")
    thread = seed_rag(
        world,
        1,
        citations=(
            citation(
                document_id=str(doc.id),
                chunk_id=str(doc.chunks[0]),
                knowledge_base_id=str(private.id),
            ),
        ),
        answer_text="PRIVATE_ANSWER",
        bases=(private,),
    )
    client = world.client_as(world.carole, world.acme)
    assert (
        client.get(f"/api/conversations/{thread}").json()["exchanges"][0]["answer"]["status"]
        == "shown"
    )
    world.execute(
        world.acme,
        "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
        private.id,
        world.carole.id,
    )
    response = client.get(f"/api/conversations/{thread}")
    assert response.status_code == 200
    view = response.json()
    assert view["exchanges"][0]["answer"] == {"status": "hidden"}
    assert view["exchanges"][0]["question"] == "user 0"
    assert "PRIVATE_ANSWER" not in response.text and "Private document.pdf" not in response.text
    assert "Private base" not in response.text
    world.execute(
        world.acme,
        "INSERT INTO knowledge_base_members (organization_id, knowledge_base_id, user_id, role, "
        "created_at, updated_at) VALUES (%s, %s, %s, 'reader', now(), now())",
        world.acme,
        private.id,
        world.carole.id,
    )
    assert (
        client.get(f"/api/conversations/{thread}").json()["exchanges"][0]["answer"]["text"]
        == "PRIVATE_ANSWER"
    )


def test_blocks_and_sources_recomputed(kb_world):
    world = kb_world
    doc = world.indexed_document(
        world.contrats, ["France: 10. Italie: 20. PASSAGE_MARKER"], name="Current document.pdf"
    )
    thread = seed_rag(
        world,
        1,
        citations=(
            citation(
                document_id=str(doc.id),
                chunk_id=str(doc.chunks[0]),
                knowledge_base_id=str(world.contrats.id),
            ),
        ),
        answer_text="| Pays | Nombre |\n| --- | --- |\n| France | 10 [1] |\n| Italie | 20 [1] |",
        bases=(world.contrats,),
    )
    client = world.client_as(world.carole, world.acme)
    response = client.get(f"/api/conversations/{thread}")
    assert response.status_code == 200
    answer = response.json()["exchanges"][0]["answer"]
    assert answer["citations"][0]["document_name"] == "Current document.pdf"
    assert answer["citations"][0]["knowledge_base_name"] == world.contrats.name
    assert answer["blocks"]
    assert "PASSAGE_MARKER" not in response.text


def test_header(kb_world):
    world = kb_world
    thread = seed_rag(world, 1, bases=(world.contrats, world.rh))
    client = world.client_as(world.carole, world.acme)
    view = client.get(f"/api/conversations/{thread}").json()
    shown = {"readable": 1, "total": 2, "names": [world.contrats.name], "ids": None}
    assert view["knowledge_bases"] == shown
    assert view["continuation"]["possible"]
    set_rules(world, world.acme, [GEMINI], GEMINI)
    view = client.get(f"/api/conversations/{thread}").json()
    assert view["continuation"] == {"possible": False, "reason": "model_unavailable"}


def test_analyst_results_and_none(world):
    person = world.carole
    conv = org_row(
        "conversations",
        world.acme,
        person.id,
        agent_name="analyst",
        created_at=world.now,
        last_message_at=world.now,
    )
    set_context(world.conn, org=world.acme, user=person.id)
    insert(world.conn, "conversations", conv)
    result = org_row(
        "conversation_messages",
        world.acme,
        person.id,
        conversation_id=conv["id"],
        seq=0,
        role="assistant",
        content="Completed",
        outcome="no_source",
        citations=Jsonb([]),
        created_at=world.now,
    )
    insert(world.conn, "conversation_messages", result)
    for position, (status, question) in enumerate(
        (("completed", "First"), ("refused", "Second"), ("pending", "Third"))
    ):
        insert(
            world.conn,
            "analyses",
            org_row(
                "analyses",
                world.acme,
                person.id,
                conversation_id=conv["id"],
                status=status,
                request=question,
                message_id=result["id"] if status == "completed" else None,
                created_at=world.now + timedelta(seconds=position),
                finished_at=None
                if status == "pending"
                else world.now + timedelta(seconds=position),
            ),
        )
    world.conn.commit()
    client = world.client_as(world.carole, world.acme)
    response = client.get(f"/api/conversations/{conv['id']}")
    assert response.status_code == 200
    exchanges = response.json()["exchanges"]
    assert [turn["question"] for turn in exchanges] == ["First", "Second", "Third"]
    assert [turn["answer"]["status"] for turn in exchanges] == ["shown", "none", "none"]


def test_configured_resume_id_only_while_agent_is_accessible(kb_world):
    world = kb_world
    agent = world.agent(world.alice, [world.contrats], shared_with=[world.carole])
    thread = seed_rag(
        world,
        1,
        agent_name="configured",
        configured_agent_id=agent.id,
        bases=(world.contrats,),
    )
    client = world.client_as(world.carole, world.acme)
    view = client.get(f"/api/conversations/{thread}").json()
    assert view["continuation"]["possible"]
    assert view["configured_agent_id"] == str(agent.id)
    world.execute(
        world.acme,
        "DELETE FROM configured_agent_shares WHERE agent_id = %s AND user_id = %s",
        agent.id,
        world.carole.id,
    )
    view = client.get(f"/api/conversations/{thread}").json()
    assert view["continuation"] == {"possible": False, "reason": "agent_unavailable"}
    assert view["configured_agent_id"] is None
