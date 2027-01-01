"""Requests built from the application's routes, for the tests that sweep every route (CSRF, AC-12;
anonymous refusal, AC-30). They extend themselves to the routes of later phases.

`iter_route_contexts` (FastAPI 0.165, routers included lazily) yields the effective routes. Each
request gets random UUIDs in the path, a random `X-Organization-Id` and the smallest JSON body that
validates against the route's body model, so that the refusal under test never depends on the
order in which FastAPI checks dependencies and body (plan P11). A route whose body is raw bytes
(spec 004: the upload) has its sample in `RAW_BODY_SAMPLES`: headers and content; `sample_request`
gives the keyword arguments of either kind.
"""

import json
import re
import uuid
from typing import Any

from fastapi import FastAPI
from fastapi.routing import RouteContext, iter_route_contexts
from pydantic import TypeAdapter

from app.core import authz
from app.core.config import Settings
from app.main import create_app
from app.schemas.copilot import CopilotAsk
from app.schemas.forge import OpenedAction
from app.schemas.regular_tasks import RegularTaskChange, RegularTaskCreate
from app.schemas.workflows import WorkflowInput
from tests.fakes.models import fake_models

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def inventory_app() -> FastAPI:
    """The application as configured for tests, built without touching the database (only its
    routes are read: the lifespan never runs)."""
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="postgresql+psycopg://unused@127.0.0.1:1/unused",
    )
    return create_app(fake_models(), settings=settings)


def api_routes() -> list[RouteContext]:
    return [r for r in iter_route_contexts(inventory_app().routes) if r.name is not None]


def opened_by_a_link(route: RouteContext) -> bool:
    """Whether `route` reads the link of a browser (spec 042): then it has no session, so no CSRF
    token (`tests/api/test_copilot_routes.py` sweeps these routes)."""

    def reads(dependant: Any) -> bool:
        return any(authz.opened_by_a_link(d.call) or reads(d) for d in dependant.dependencies)

    return reads(route.dependant)


# Path parameters that are not UUIDs (spec 004: the number of a citation; spec 031: a part of the
# sheet of the support).
PATH_SAMPLES = {"n": "1", "part": "organization"}


def concrete_path(path: str) -> str:
    """`/organization/members/{user_id}` → `/organization/members/<random uuid>`; the
    others get their sample (`PATH_SAMPLES`), so that the request stays valid."""
    return re.sub(
        r"\{([^}]+)\}",
        lambda match: PATH_SAMPLES.get(match.group(1)) or str(uuid.uuid4()),
        path,
    )


# Routes whose body is raw bytes, not a JSON model: their smallest valid request (headers, body).
# The upload (spec 004, plan P4): `Content-Length` is set by the client from the body.
RAW_BODY_SAMPLES: dict[str, tuple[dict[str, str], bytes]] = {
    "upload_document": (
        {
            "Content-Type": "application/octet-stream",
            "X-File-Name": "exemple.pdf",
            "X-Upload-Batch-Size": "1",
        },
        b"%PDF-1.4 minimal sample",
    ),
}


def sample_request(route: RouteContext, headers: dict[str, str]) -> dict[str, Any]:
    """Keyword arguments of `client.request(method, path, **…)` for a minimal valid request to
    `route`, with `headers` added: a JSON body (`sample_body`), or a raw one."""
    raw = RAW_BODY_SAMPLES.get(route.name or "")
    if raw is not None:
        raw_headers, content = raw
        return {"headers": headers | raw_headers, "content": content}
    return {"headers": headers, "json": sample_body(route)}


def sample_body(route: RouteContext) -> Any:
    """Smallest valid JSON body for `route` (None when it takes no body)."""
    params = route.dependant.body_params
    if not params:
        return None
    if len(params) == 1 and not getattr(params[0].field_info, "embed", False):
        return _valid_sample(params[0].field_info.annotation)
    return {p.alias: _valid_sample(p.field_info.annotation) for p in params}


def _valid_sample(annotation: Any) -> Any:
    adapter: TypeAdapter[Any] = TypeAdapter(annotation)
    schema = adapter.json_schema()
    value = _sample(schema, schema.get("$defs", {}))
    # The generic minimal workflow sample is on bases, not mail (spec 023); a question to the
    # copilot, on a base and no page (spec 042).
    if annotation in (WorkflowInput, CopilotAsk):
        value["knowledge_base_ids"] = [str(uuid.uuid4())]
    if annotation is OpenedAction:  # spec 040: one that names nothing to launch
        value["kind"] = "make_agent"
    if annotation is RegularTaskCreate:  # spec 063: a time zone that exists
        value["schedule"]["timezone"] = "Europe/Paris"
    if annotation is RegularTaskChange:  # at least one thing to change
        value["status"] = "paused"
    try:
        adapter.validate_json(json.dumps(value))
    except ValueError as exc:  # pragma: no cover - tells the next phase what to extend
        raise AssertionError(
            f"tests/route_requests.py cannot build a valid body for {annotation!r}: extend "
            f"_sample() ({exc})"
        ) from exc
    return value


# The first one matching a string's `pattern` is used. `ModelId` (spec 003): the platform default
# model, so that a list of one id with that id as default is valid (`OrganizationModelsUpdate`).
# `DriveId` (spec 006): the identifier of no folder. Then a fingerprint (spec 018): of no launch.
# The last one is a challenge, or a code, of the browser copilot (spec 042).
_STRING_CANDIDATES = (
    "0123456789abcdef01234567",  # a dataset of data.gouv.fr (spec 051)
    "01234567-89ab-4def-8123-456789abcdef",
    "x",
    "acme.example",
    "user@example.com",
    "2026-11-24T12:00:00Z",
    "anthropic:claude-opus-5-5",
    "1sampleFolder0001",
    "0" * 64,
    "A" * 43,
    "UTC",  # a timezone (spec 052)
)


def _sample(schema: dict[str, Any], defs: dict[str, Any]) -> Any:
    if "$ref" in schema:
        return _sample(defs[schema["$ref"].rsplit("/", 1)[-1]], defs)
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    for combinator in ("anyOf", "oneOf", "allOf"):
        if combinator in schema:
            options = [o for o in schema[combinator] if o.get("type") != "null"]
            return _sample(options[0], defs)
    kind = schema.get("type")
    if kind == "object":
        required = set(schema.get("required", ()))
        props = schema.get("properties", {})
        return {name: _sample(sub, defs) for name, sub in props.items() if name in required}
    if kind == "array":
        return [_sample(schema.get("items", {}), defs) for _ in range(schema.get("minItems", 0))]
    if kind == "string":
        return _string(schema)
    if kind == "integer":
        return max(1, int(schema.get("minimum", 1)))
    if kind == "number":
        return float(max(1, schema.get("minimum", 1)))
    if kind == "boolean":
        return True
    return None


def _string(schema: dict[str, Any]) -> str:
    if schema.get("format") == "uuid":
        return str(uuid.uuid4())
    if schema.get("format") == "date-time":
        return "2026-11-24T12:00:00Z"
    pattern = schema.get("pattern")
    if pattern is None:
        return "x" * max(1, schema.get("minLength", 1))
    for candidate in _STRING_CANDIDATES:
        if re.search(pattern, candidate):
            return candidate
    return "x"  # rejected by `_valid_sample`, with a message saying what to extend
