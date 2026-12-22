import json

from app.ingestion.embedding_input import prepare_embedding_input


def count_input_tokens(text: str) -> int:
    return len(text.split()) + 2


def test_context_uses_the_passage_document_and_sections() -> None:
    text = "Trois mois.\n\nDélai confirmé."
    contract = prepare_embedding_input(
        "context-v1",
        " Bail\tNord ",
        (" Conditions\n générales ", "", "Résiliation"),
        text,
        count_input_tokens,
    )
    notice = prepare_embedding_input(
        "context-v1", "Notice Sud", ("Terms", "Renewal"), text, count_input_tokens
    )
    title_only = prepare_embedding_input("context-v1", "Bail", (), text, count_input_tokens)
    assert contract.text == f"Bail Nord\nConditions générales > Résiliation\n\n{text}"
    assert notice.text == f"Notice Sud\nTerms > Renewal\n\n{text}"
    assert title_only.text == f"Bail\n\n{text}"
    assert not contract.context_omitted
    raw = prepare_embedding_input("raw-v1", "Notice Sud", ("Terms",), text, count_input_tokens)
    assert raw.text == text and not raw.context_omitted


def test_limits_keep_the_body_and_prefer_the_closest_heading() -> None:
    text = "Three months."
    prepared = prepare_embedding_input(
        "context-v1",
        "Bail",
        ("Anciens paramètres annexes", "Délai"),
        text,
        count_input_tokens,
        max_tokens=6,
    )
    assert prepared.text == f"Bail\nDélai\n\n{text}"
    assert count_input_tokens(prepared.text) == 6
    raw = prepare_embedding_input(
        "context-v1", "Bail", ("Délai",), text, count_input_tokens, max_tokens=4
    )
    assert raw.text == text and raw.context_omitted


def test_utf8_frame_budget_is_checked_alongside_tokens() -> None:
    text = 'Échéance "avril".'
    byte_limit = 28
    prepared = prepare_embedding_input(
        "context-v1",
        "合同文書" * 50,
        ("Délai",),
        text,
        count_input_tokens,
        max_text_bytes=byte_limit,
    )
    assert prepared.text.endswith(text)
    assert prepared.text.startswith("合")
    assert "合同文書" * 50 not in prepared.text
    assert len(json.dumps(prepared.text, ensure_ascii=False).encode("utf-8")) - 2 <= byte_limit
