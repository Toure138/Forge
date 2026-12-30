"""API contract of the Missions (spec 033): `app/schemas/missions.py` mirrors the CHECK constraints
of migration 0028 (`app/db/tables.py`)."""

from typing import Any, get_args

import pytest
from pydantic import ValidationError

from app.agents.capabilities.labels import KeptLabel
from app.agents.capabilities.registry import CAPABILITIES
from app.db import tables
from app.schemas import missions
from app.schemas.missions import ApproveMission, MissionFinal, MissionTask


def test_literals_mirror_the_database_and_the_registry() -> None:
    assert get_args(missions.MissionStatus) == tables.MISSION_STATUS_VALUES
    assert get_args(missions.TaskState) == tables.MISSION_TASK_STATE_VALUES
    assert get_args(missions.MissionLimit) == tables.MISSION_LIMIT_VALUES
    assert get_args(missions.MissionEnding) == tables.MISSION_ENDING_VALUES
    assert get_args(KeptLabel) == tables.MISSION_LABEL_VALUES
    assert set(get_args(missions.MissionCapability)) == set(CAPABILITIES)


def test_an_approval_names_an_offer_and_nothing_else() -> None:
    assert ApproveMission.model_validate({"offer": "a" * 64})
    bodies: list[dict[str, Any]] = [
        {},
        {"offer": ""},
        {"offer": "a" * 65},
        {"offer": "a", "max_cost_usd": 50},
    ]
    for body in bodies:
        with pytest.raises(ValidationError):
            ApproveMission.model_validate(body)


def test_a_partial_result_says_so() -> None:
    final: dict[str, Any] = {
        "text": "Trois mois.",
        "outcome": "answered",
        "citations": [],
        "message_id": "7b0f3a52-6a0e-4b1e-9a57-0c5a3f3c0d11",
        "states": ["done", "skipped"],
        "readings": [],
        "ending": "incomplete",
        "findings": [{"item": 0, "cause": "not_found"}],
        "limits": [],
        "incomplete": False,
        "truncated": False,
    }
    with pytest.raises(ValidationError):
        MissionFinal.model_validate(final)
    assert MissionFinal.model_validate(final | {"incomplete": True})
    with pytest.raises(ValidationError):  # a finding keeps it from being complete
        MissionFinal.model_validate(final | {"ending": "complete"})
    assert MissionFinal.model_validate(final | {"ending": "complete", "findings": []})


def test_a_task_waits_for_earlier_ones_only() -> None:
    task = MissionTask(name="a", capability="search", instructions="b", expected="c", after=(0,))
    with pytest.raises(ValidationError):
        missions.MissionPlan(
            understanding=missions.Understanding(goal="a", deliverable="b"), tasks=(task,)
        )
