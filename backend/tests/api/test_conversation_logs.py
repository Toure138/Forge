"""History actions keep private text out of logs and audit events."""

import logging

from tests.api.test_conversation_reading import seed_rag


def test_history_management_does_not_log_private_text(world, caplog):
    marker = "PRIVATE_HISTORY_MARKER_91532"
    thread = seed_rag(world, 1, answer_text=marker)
    client = world.client_as(world.carole, world.acme)
    title = marker + "_title"
    before = len(world.audit(world.acme))
    with caplog.at_level(logging.DEBUG):
        assert client.put(
            f"/api/conversations/{thread}/title", json={"title": title}
        ).status_code == 200
        assert client.post(
            "/api/conversations/list", json={"words": title}
        ).status_code == 200
        assert client.get(f"/api/conversations/{thread}").status_code == 200
        invalid = client.put(
            f"/api/conversations/{thread}/title", json={"title": marker + "\n"}
        )
        assert invalid.status_code == 422
        assert marker not in invalid.text
        assert client.delete(f"/api/conversations/{thread}").status_code == 204
        missing = client.get(f"/api/conversations/{thread}")
    assert missing.status_code == 404
    assert marker not in missing.text
    assert marker not in caplog.text
    assert len(world.audit(world.acme)) == before
