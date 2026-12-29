"""Documents and search: API contract (spec 004, T012; plan « Schémas Pydantic »).

FR-28 (closed list of error reasons), FR-40 (shape of a search result), FR-44 (shape of a citation),
FR-49 (states of a citation). The closed lists mirror the CHECK constraints of `app/db/tables.py`.
"""

from datetime import UTC, datetime
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.db import tables
from app.schemas import documents, search
from app.schemas.documents import Document, DocumentPage
from app.schemas.search import (
    Citation,
    CitationView,
    PassageAddress,
    SearchHit,
    SearchRequest,
    SearchResults,
)

PLAN_LISTS: dict[str, tuple[str, ...]] = {
    "MediaType": (
        "pdf",
        "docx",
        "pptx",
        "xlsx",
        "png",
        "jpeg",
        "tiff",
        "txt",
        "md",
        "csv",
        "html",
    ),
    "DocumentStatus": ("pending", "processing", "indexed", "error"),
    "DocumentErrorReason": (
        "password_protected",
        "unreadable",
        "no_text",
        "too_long",
        "dangerous_content",
        "timeout",
        "internal_error",
    ),
    "LocationKind": ("page", "slide", "sheet", "none"),
}

SCHEMA_LISTS: dict[str, Any] = {
    "MediaType": documents.MediaType,
    "DocumentStatus": documents.DocumentStatus,
    "DocumentErrorReason": documents.DocumentErrorReason,
    "LocationKind": search.LocationKind,
}

TABLE_LISTS: dict[str, tuple[str, ...]] = {
    "MediaType": tables.MEDIA_TYPE_VALUES,
    "DocumentStatus": tables.DOCUMENT_STATUS_VALUES,
    "DocumentErrorReason": tables.DOCUMENT_ERROR_REASON_VALUES,
    "LocationKind": tables.LOCATION_KIND_VALUES,
}


@pytest.mark.parametrize("name", list(PLAN_LISTS))
def test_closed_lists_match_plan(name: str) -> None:
    assert get_args(SCHEMA_LISTS[name]) == PLAN_LISTS[name]


@pytest.mark.parametrize("name", list(TABLE_LISTS))
def test_closed_lists_mirror_table_checks(name: str) -> None:
    assert get_args(SCHEMA_LISTS[name]) == TABLE_LISTS[name]


# --- SearchRequest ------------------------------------------------------------------------------


def _search(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"query": "préavis de résiliation", "knowledge_base_ids": [str(uuid4())]}
    body.update(overrides)
    return body


def _ids(count: int) -> list[str]:
    return [str(uuid4()) for _ in range(count)]


@pytest.mark.parametrize(
    ("query", "valid"),
    [("", False), ("   ", False), ("a", True), ("x" * 2000, True), ("x" * 2001, False)],
    ids=["empty", "blank", "one_char", "2000_chars", "2001_chars"],
)
def test_search_request_query_bounds(query: str, valid: bool) -> None:
    if valid:
        assert SearchRequest.model_validate(_search(query=query)).query == query
    else:
        with pytest.raises(ValidationError, match="query"):
            SearchRequest.model_validate(_search(query=query))


@pytest.mark.parametrize(
    ("count", "valid"),
    [(0, False), (1, True), (10, True), (11, False)],
)
def test_search_request_bounds(count: int, valid: bool) -> None:
    """1 to 10 bases (`RAG_MAX_KNOWLEDGE_BASES`), `limit` 1 to 20 (`SEARCH_MAX_RESULTS`)."""
    body = _search(knowledge_base_ids=_ids(count))
    if valid:
        request = SearchRequest.model_validate(body)
        assert len(request.knowledge_base_ids) == count
        assert all(isinstance(kb, UUID) for kb in request.knowledge_base_ids)
        assert request.limit == 10  # default
    else:
        with pytest.raises(ValidationError, match="knowledge_base_ids"):
            SearchRequest.model_validate(body)


def test_search_request_refuses_duplicate_bases() -> None:
    same = str(uuid4())
    with pytest.raises(ValidationError, match="knowledge_base_ids"):
        SearchRequest.model_validate(_search(knowledge_base_ids=[same, same.upper()]))


@pytest.mark.parametrize(
    ("limit", "valid"), [(0, False), (1, True), (20, True), (21, False), (-1, False)]
)
def test_search_request_limit_bounds(limit: int, valid: bool) -> None:
    if valid:
        assert SearchRequest.model_validate(_search(limit=limit)).limit == limit
    else:
        with pytest.raises(ValidationError, match="limit"):
            SearchRequest.model_validate(_search(limit=limit))


@pytest.mark.parametrize("extra", ["model_id", "user_id", "organization_id", "embedding_model"])
def test_search_request_forbids_unknown_fields(extra: str) -> None:
    with pytest.raises(ValidationError, match=extra):
        SearchRequest.model_validate(_search(**{extra: "x"}))


def test_search_bounds_match_settings_defaults() -> None:
    """The contract's bounds are the platform defaults (the route applies a lower operator
    value)."""
    defaults = Settings.model_fields
    assert defaults["rag_max_knowledge_bases"].default == search.MAX_SEARCH_KNOWLEDGE_BASES
    assert defaults["search_max_results"].default == search.MAX_SEARCH_RESULTS


# --- Results and citations --------------------------------------------------------------------


def _address(**overrides: Any) -> dict[str, Any]:
    address: dict[str, Any] = {
        "location_kind": "page",
        "page_start": 3,
        "page_end": 4,
        "heading_path": ["Contrat", "Résiliation"],
    }
    address.update(overrides)
    return address


@pytest.mark.parametrize(
    ("start", "end", "valid"),
    [
        (None, None, True),
        (1, 1, True),
        (2, 5, True),
        (None, 2, False),
        (2, None, False),
        (0, 1, False),
        (3, 2, False),
    ],
)
def test_passage_address_pages_like_the_table_check(
    start: int | None, end: int | None, valid: bool
) -> None:
    """Same rule as `ck_chunks_pages`: both pages or none, 1 <= start <= end."""
    body = _address(page_start=start, page_end=end)
    if valid:
        assert PassageAddress.model_validate(body).page_end == end
    else:
        with pytest.raises(ValidationError):
            PassageAddress.model_validate(body)


def _citation(n: int = 1) -> dict[str, Any]:
    return {
        "n": n,
        "chunk_id": str(uuid4()),
        "document_id": str(uuid4()),
        "document_name": "Contrat cadre.pdf",
        "knowledge_base_id": str(uuid4()),
        "address": _address(),
        "text": "Le préavis est de trois mois.",
        "drive_path": None,
    }


def test_search_hit_and_results_shape() -> None:
    """FR-40: each hit has its document, its address, its text and its proximity score, in order."""
    hit = {
        "rank": 1,
        "score": 0.83,
        "chunk_id": str(uuid4()),
        "document_id": str(uuid4()),
        "document_name": "../../config.pdf",
        "knowledge_base_id": str(uuid4()),
        "address": _address(),
        "text": "Le préavis est de trois mois.",
        "embedding_model": "fake-embedder@1",
        "drive_path": None,
    }
    results = SearchResults.model_validate({"hits": [hit], "drive_notice": None})
    dumped = results.model_dump(mode="json")["hits"][0]
    assert set(dumped) == set(hit)
    assert dumped["address"] == _address()
    with pytest.raises(ValidationError, match="rank"):
        SearchHit.model_validate({**hit, "rank": 0})


def test_citation_numbers_start_at_one() -> None:
    assert Citation.model_validate(_citation(1)).n == 1
    with pytest.raises(ValidationError, match="n"):
        Citation.model_validate(_citation(0))


def test_citation_view_has_text_only_when_available() -> None:
    """FR-49: `available` carries the citation (and its text); `document_deleted` and
    `access_removed` carry nothing of the passage."""
    available = CitationView.model_validate({"status": "available", "citation": _citation()})
    assert available.citation is not None
    assert available.citation.text == "Le préavis est de trois mois."

    for status in ("document_deleted", "access_removed"):
        view = CitationView.model_validate({"status": status, "citation": None})
        assert view.model_dump(mode="json") == {
            "status": status,
            "citation": None,
            "preview": None,
        }
        with pytest.raises(ValidationError, match="citation"):
            CitationView.model_validate({"status": status, "citation": _citation()})

    with pytest.raises(ValidationError, match="citation"):
        CitationView.model_validate({"status": "available", "citation": None})
    with pytest.raises(ValidationError):
        CitationView.model_validate({"status": "hidden", "citation": None})


# --- Documents ----------------------------------------------------------------------------------


def _document(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": str(uuid4()),
        "name": "<img src=x onerror=alert(1)>.pdf",
        "media_type": "pdf",
        "size_bytes": 1234,
        "status": "pending",
        "error_reason": None,
        "page_count": None,
        "created_at": datetime(2026, 12, 4, 9, 0, tzinfo=UTC),
        "indexed_at": None,
        "source": "upload",
    }
    body.update(overrides)
    return body


def test_document_error_reason_only_in_error() -> None:
    """Same rule as `ck_documents_error_reason`: a reason exactly when the status is `error`."""
    assert (
        Document.model_validate(_document(status="error", error_reason="too_long")).error_reason
        == "too_long"
    )
    with pytest.raises(ValidationError, match="error_reason"):
        Document.model_validate(_document(status="error", error_reason=None))
    with pytest.raises(ValidationError, match="error_reason"):
        Document.model_validate(_document(status="indexed", error_reason="timeout"))
    with pytest.raises(ValidationError):
        Document.model_validate(_document(status="error", error_reason="stack trace here"))


def test_document_page_counts_every_status() -> None:
    page = {
        "items": [_document()],
        "next_before": None,
        "counts": {"pending": 1, "processing": 0, "indexed": 0, "error": 0},
    }
    assert DocumentPage.model_validate(page).counts["pending"] == 1
    with pytest.raises(ValidationError, match="counts"):
        DocumentPage.model_validate({**page, "counts": {"pending": 1}})
