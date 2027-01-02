"""The fixed text of the direct answers. A changed text is a new version."""

import hashlib

from app.agents.assistant.prompts import (
    ASSISTANT_PROMPT_VERSION,
    EXTERNAL_TOOLS_RULES,
    SYSTEM_PROMPT,
)

FINGERPRINTS = {
    "assistant-v4-external-v1": "338c181ab18ba7b615c9e5d027461db4367043e3094e56ea66941fbc8c6f51af"
}


def test_the_prompt_is_the_one_of_its_version() -> None:
    texts = f"{SYSTEM_PROMPT}\0{EXTERNAL_TOOLS_RULES}"
    assert {ASSISTANT_PROMPT_VERSION: hashlib.sha256(texts.encode()).hexdigest()} == FINGERPRINTS


def test_a_chart_is_a_table_that_forge_draws() -> None:
    """Spec 065, AC-2."""
    assert "never say that you cannot make a chart" in SYSTEM_PROMPT
    assert "Never draw with characters" in SYSTEM_PROMPT
    assert "without any unit or currency that the person did not give" in SYSTEM_PROMPT
