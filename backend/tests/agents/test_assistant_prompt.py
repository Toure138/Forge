"""The fixed text of the direct answers. A changed text is a new version."""

import hashlib

from app.agents.assistant.prompts import (
    ASSISTANT_PROMPT_VERSION,
    EXTERNAL_TOOLS_RULES,
    SYSTEM_PROMPT,
)

FINGERPRINTS = {
    "assistant-v4-external-v1": "cd09bfec8af6f8e4062805ac9a0fe212bffd3491d46418fa3325667e1ddb922d"
}


def test_the_prompt_is_the_one_of_its_version() -> None:
    texts = f"{SYSTEM_PROMPT}\0{EXTERNAL_TOOLS_RULES}"
    assert {ASSISTANT_PROMPT_VERSION: hashlib.sha256(texts.encode()).hexdigest()} == FINGERPRINTS


def test_a_chart_is_a_table_that_forge_draws() -> None:
    """Spec 065, AC-2."""
    assert "never say that you cannot make a chart" in SYSTEM_PROMPT
    assert "Never draw with characters" in SYSTEM_PROMPT
