"""Model rules of an organization through the API (spec 003): initial state (AC-7, FR-9)."""

import uuid

from tests.factories import World

# Another available entry of TEST_CATALOG (with `settings_for_tests()`, every provider is set).
OTHER_PLATFORM_DEFAULT = "google_genai:gemini-test"


def test_new_organization_starts_with_platform_default(world: World) -> None:
    """AC-7 (new organizations), FR-9: the platform default AT CREATION TIME (`LLM_MODEL` of the
    running application, not the value frozen in migration 0003) is the sole allowed model and
    the default of the new organization."""
    client = world.client_as(world.alice, settings={"llm_model": OTHER_PLATFORM_DEFAULT})

    response = client.post("/api/organizations", json={"name": "Initech"})

    assert response.status_code == 201, response.text
    org = uuid.UUID(response.json()["id"])
    assert world.query(
        org, "SELECT id, allowed_model_ids, default_model_id FROM organizations"
    ) == [
        {
            "id": org,
            "allowed_model_ids": [OTHER_PLATFORM_DEFAULT],
            "default_model_id": OTHER_PLATFORM_DEFAULT,
        }
    ]
