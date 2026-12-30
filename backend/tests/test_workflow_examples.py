"""The examples of workflows that Forge provides (spec 019, T001; plan, P1; FR-11, FR-15; AC-8).

They are texts of the interface (`frontend/src/features/workflows/examples.json`), which no route
reads: this is where the real schemas check them. An example that is no longer valid makes
`check.ps1` red, so nobody discovers it in the editor. The other tests of the backend read them
from here; what becomes of a copy: `tests/api/test_workflow_examples.py`. No database, no network.
"""

import json
import re
from copy import deepcopy
from typing import Any, Final
from uuid import uuid4

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from app.agents.blocks.limits import Limits
from app.agents.workflow.cost import maximum_micros
from app.core.config import Settings
from app.core.llm import PLATFORM_CATALOG
from app.schemas.workflows import WorkflowInput, WorkflowStep, broken_rule
from tests.conftest import REPO_ROOT

EXAMPLES_FILE: Final = REPO_ROOT / "frontend/src/features/workflows/examples.json"
SPEC_FILE: Final = REPO_ROOT / "specs/019-modeles-de-workflows/spec.md"
EXAMPLES: Final[list[dict[str, Any]]] = json.loads(EXAMPLES_FILE.read_text(encoding="utf-8"))
IDS: Final = [example["id"] for example in EXAMPLES]

# The trial with a real model that the user agreed to (Q5): this model, and this much at most.
TRIAL_MODEL: Final = "google_genai:gemini-3.8-flash"
TRIAL_CAP_MICROS: Final = 8_140_000

BLOCKS: Final = {
    "Demander": "ask",
    "Chercher": "search",
    "Faire valider": "approve",
    "Lire": "read",
    "Rédiger": "write",
}


class Example(BaseModel):
    """An example, and nothing else: no base, no model."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str
    suited_base: str
    steps: list[WorkflowStep]


def sent(example: dict[str, Any], /, *bases: object, **fields: Any) -> dict[str, Any]:
    """What the editor sends for `example` once `bases` are chosen, with `fields` changed."""
    return {
        "name": example["name"],
        "description": example["description"],
        "default_model_id": None,
        "knowledge_base_ids": [str(base) for base in bases],
        "steps": example["steps"],
        **fields,
    }


def accepted(example: dict[str, Any]) -> WorkflowInput:
    """`example` as the server takes it: the check that keeps a wrong one out of Forge."""
    Example.model_validate(example)
    workflow = WorkflowInput.model_validate(sent(example, uuid4()))
    broken = broken_rule(workflow.steps)
    if broken is not None:
        raise ValueError(f"{example['id']}: {broken.rule}, step {broken.step_index}")
    return workflow


# --- what the spec says of them ---


def cells(line: str) -> list[str]:
    return [cell.strip().strip("*") for cell in line.strip().strip("|").split("|")]


def step_of(block: str, name: str, setting: str) -> dict[str, Any]:
    """The step that a line of a table of the spec describes."""
    quoted = re.findall(r"« (.+?) »", setting)
    step: dict[str, Any] = {"block": BLOCKS[block], "name": name}
    match step["block"]:
        case "ask":
            asked = re.findall(r"« (.+?) » \((courte|longue), (obligatoire|facultative)\)", setting)
            assert len(asked) == len(quoted) > 0
            kinds = {"courte": "short", "longue": "long"}
            return step | {
                "questions": [
                    {"text": text, "kind": kinds[kind], "required": need == "obligatoire"}
                    for text, kind, need in asked
                ]
            }
        case "search":
            found = re.search(r"(\d+) documents$", setting)
            assert found is not None
            by_topic = setting.startswith("Par sujet")
            assert by_topic == ("plus la réponse 1" in setting)
            assert by_topic or "Documents récents, depuis 30 jours" in setting
            return step | {
                "mode": "topic" if by_topic else "recent",
                "text": quoted[0] if by_topic else "",
                "question_indexes": [0] if by_topic else [],
                "recent_days": 30,
                "max_documents": int(found[1]),
            }
        case "approve":
            return step | {"message": quoted[0]}
        case _:
            return step | {"instructions": quoted[0]}


def examples_of_the_spec() -> list[dict[str, Any]]:
    """The examples as the user agreed to them, without their `id`."""
    _, _, after = SPEC_FILE.read_text(encoding="utf-8").partition("## Les exemples fournis")
    summary, *sections = re.split(r"^### \d\. ", after, flags=re.MULTILINE)
    facts = [cells(line) for line in summary.splitlines() if re.match(r"\| \d", line)]
    assert len(facts) == len(sections)
    found = []
    for (_, name, purpose, count, documents, base), section in zip(facts, sections, strict=True):
        section = section.partition("\n### ")[0]
        assert section.startswith(f"{name}\n")
        rows = [cells(line) for line in section.splitlines() if re.match(r"\| \d", line)]
        steps = [step_of(block, step, setting) for _, block, step, setting in rows]
        assert len(steps) == int(count)
        assert [s["max_documents"] for s in steps if s["block"] == "search"] == [int(documents)]
        found.append(
            {"name": name, "description": f"{purpose}.", "suited_base": base, "steps": steps}
        )
    return found


@pytest.mark.parametrize("example", EXAMPLES, ids=IDS)
def test_each_example_is_valid(example: dict[str, Any]) -> None:
    """AC-8 (FR-6, FR-15): the texts and settings of the spec, to the letter. Once a base is chosen,
    the server accepts it, and keeps its steps exactly as they are: no setting is left out."""
    workflow = accepted(example)
    # `period` is a setting of the calendar only (spec 029): null elsewhere.
    kept = [step.model_dump(mode="json", exclude_none=True) for step in workflow.steps]
    assert kept == example["steps"]
    assert (workflow.name, workflow.description) == (example["name"], example["description"])
    agreed = examples_of_the_spec()
    assert len(agreed) == len(EXAMPLES) == len(set(IDS)) == 5
    assert {k: v for k, v in example.items() if k != "id"} == agreed[EXAMPLES.index(example)]


def texts_of(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [text for part in value.values() for text in texts_of(part)]
    if isinstance(value, list):
        return [text for part in value for text in texts_of(part)]
    return [value] if isinstance(value, str) else []


def test_nothing_but_texts_and_settings() -> None:
    """AC-8 (FR-11): no base, document, person, organization nor AI model: neither a field for one,
    nor an identifier, an address, a link or a name of model in a text."""
    identifier = re.compile(r"[0-9a-f]{8}|@|://|www\.|_id\b", re.IGNORECASE)
    models = {
        name.casefold()
        for entry in PLATFORM_CATALOG.entries
        for name in (entry.id, entry.model_name, entry.display_name, entry.provider)
    } | {"gemini", "claude", "gpt", "google", "anthropic", "openai", "ollama"}
    for example in EXAMPLES:
        Example.model_validate(example)
        assert re.fullmatch(r"[a-z]+", example["id"])
        for text in texts_of(example):
            assert identifier.search(text) is None, text
            words = set(re.findall(r"\w+", text.casefold()))
            assert not [name for name in models if name in text.casefold().split()], text
            assert not words & {"modèle", "modèles", "forge", "acme", "globex"}, text


def test_a_broken_example_is_refused() -> None:
    """AC-8 (FR-15): the check does see a step out of place, an invented sixth block, a base or a
    model, in the example or in one of its steps."""
    good = EXAMPLES[0]
    accepted(good)

    def changed(**fields: Any) -> dict[str, Any]:
        return deepcopy(good) | fields

    steps, base = good["steps"], str(uuid4())
    moved = [*(step for step in steps if step["block"] != "approve"), steps[2]]
    with pytest.raises(ValueError, match="approve_before_step"):
        accepted(changed(steps=moved))
    invented = {"block": "send", "name": "Envoyer", "instructions": "Envoie le tableau."}
    for wrong, error in (
        (changed(steps=[*steps[:-1], invented, steps[-1]]), "union_tag_invalid"),
        (changed(knowledge_base_ids=[base]), "extra_forbidden"),
        (changed(default_model_id=TRIAL_MODEL), "extra_forbidden"),
        (changed(steps=[steps[0], steps[1] | {"knowledge_base_ids": [base]}]), "extra_forbidden"),
    ):
        with pytest.raises(ValidationError, match=error):
            accepted(wrong)


def test_trial_stays_under_the_agreed_cap() -> None:
    """Q5: what the five launches of the trial can cost at most, with the prices of the real
    catalog. Above what the user agreed to, there is no trial."""
    entry = PLATFORM_CATALOG.require(TRIAL_MODEL)
    limits = Limits.from_settings(Settings.model_construct())  # the highest there are
    maximums = [maximum_micros(entry, accepted(example).steps, limits) for example in EXAMPLES]
    assert min(maximums) > 0
    assert sum(maximums) <= TRIAL_CAP_MICROS, maximums
