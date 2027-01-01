"""AC-29 (FR-25), deny by default: every exposed route declares a permission or is exempted.

A route is protected when one of its dependencies, at any depth, carries `__forge_permission__`
(set by `authz.declare_permission`). The only exemptions are `authz.PUBLIC_ROUTES`, by operation
name. Any other route, including a plain Starlette route (no dependency tree), is flagged.

FastAPI 0.165 includes routers lazily (`app.routes` holds `_IncludedRouter` objects):
`iter_route_contexts` yields the effective routes, whose `dependant` also contains the
dependencies declared at router level.
"""

import ast
import re
import uuid
from pathlib import Path
from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import RouteContext, iter_route_contexts
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from app.core import authz
from app.main import create_app
from tests.conftest import settings_for_tests
from tests.fakes.models import fake_models
from tests.route_requests import RAW_BODY_SAMPLES, api_routes, concrete_path, sample_request

# Routes allowed to stay unprotected for a while. The agent routes of spec 000 were listed here
# until `require("agents:use")` protected them (spec 001, T036); it must stay empty.
NOT_YET_PROTECTED: frozenset[str] = frozenset()


def declares_permission(dependant: Dependant) -> bool:
    return any(
        authz.declared_permission(dep.call) is not None or declares_permission(dep)
        for dep in dependant.dependencies
    )


def declared_permissions(dependant: Dependant) -> set[str]:
    """Every permission declared in the dependency tree of a route."""
    found: set[str] = set()
    for dep in dependant.dependencies:
        permission = authz.declared_permission(dep.call)
        if permission is not None:
            found.add(permission)
        found |= declared_permissions(dep)
    return found


def unprotected_routes(app: FastAPI) -> set[str]:
    """Names of the routes that neither declare a permission nor are exempted."""
    unprotected: set[str] = set()
    for route in iter_route_contexts(app.routes):
        if route.name in authz.PUBLIC_ROUTES:
            continue
        dependant: Dependant | None = getattr(route, "dependant", None)  # None: Starlette route
        if dependant is None or not declares_permission(dependant):
            unprotected.add(route.name or repr(route))
    return unprotected


def synthetic_app() -> FastAPI:
    async def checks_members_read() -> None:
        return None

    authz.declare_permission(checks_members_read, "members:read")

    async def outer(_: Annotated[None, Depends(checks_members_read)]) -> None:
        return None

    async def unmarked() -> None:
        return None

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health", name="health")
    async def health() -> None: ...

    @app.get("/naked", name="naked")
    async def naked() -> None: ...

    @app.get("/unmarked", name="unmarked_dep")
    async def unmarked_dep(_: Annotated[None, Depends(unmarked)]) -> None: ...

    @app.get("/guarded", name="guarded")
    async def guarded(_: Annotated[None, Depends(checks_members_read)]) -> None: ...

    @app.get("/nested", name="nested")
    async def nested(_: Annotated[None, Depends(outer)]) -> None: ...

    router = APIRouter(dependencies=[Depends(checks_members_read)])

    @router.get("/router-level", name="router_level")
    async def router_level() -> None: ...

    app.include_router(router, prefix="/api")

    async def raw(request: Request) -> PlainTextResponse:
        return PlainTextResponse("raw")

    app.add_route("/raw", raw, name="raw")
    return app


def real_app() -> FastAPI:
    return create_app(fake_models(), settings=settings_for_tests())


def test_checker_flags_route_without_permission() -> None:
    assert unprotected_routes(synthetic_app()) == {"naked", "unmarked_dep", "raw"}


def synthetic_kb_app() -> FastAPI:
    """Routes gated by `require_kb` (spec 004), and one whose dependency only resembles it."""
    from app.core.authz import KbContext

    async def looks_like_require_kb(kb_id: uuid.UUID) -> uuid.UUID:
        return kb_id

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/api/knowledge-bases/{kb_id}/documents", name="kb_write")
    async def kb_write(_: Annotated[KbContext, authz.require_kb("kb:write")]) -> None: ...

    @app.delete("/api/knowledge-bases/{kb_id}", name="kb_manage")
    async def kb_manage(
        _: Annotated[KbContext, authz.require_kb("kb:manage", administer=True)],
    ) -> None: ...

    @app.get("/api/knowledge-bases/{kb_id}/fake", name="kb_fake")
    async def kb_fake(_: Annotated[uuid.UUID, Depends(looks_like_require_kb)]) -> None: ...

    return app


def test_checker_reads_kb_permissions() -> None:
    """Spec 004 (AC-79): a route gated by `require_kb` is seen as protected, with its base
    permission and `knowledge_bases:use` (step 1 of the gate); `administer=True` is readable too.
    The guard is seen red on a route without the gate."""
    app = synthetic_kb_app()
    assert unprotected_routes(app) == {"kb_fake"}
    routes = {r.name: r for r in iter_route_contexts(app.routes)}
    assert declared_permissions(routes["kb_write"].dependant) == {
        "knowledge_bases:use",
        "kb:write",
    }
    assert declared_permissions(routes["kb_manage"].dependant) == {
        "knowledge_bases:use",
        "kb:manage",
    }
    assert declares_kb_administer(routes["kb_manage"].dependant)
    assert not declares_kb_administer(routes["kb_write"].dependant)


def declares_kb_administer(dependant: Dependant) -> bool:
    """Whether a route's gate also lets `knowledge_bases:administer` in (`administer=True`)."""
    return any(
        authz.declared_kb_administer(dep.call) or declares_kb_administer(dep)
        for dep in dependant.dependencies
    )


def test_every_route_declares_permission_or_exemption() -> None:
    """AC-29 (complete since T036): no route outside `PUBLIC_ROUTES` lacks a permission."""
    assert unprotected_routes(real_app()) == set()


def test_not_yet_protected_is_empty() -> None:
    """The temporary list of phase 2 is empty: every route, agents included, is protected."""
    assert frozenset() == NOT_YET_PROTECTED


def test_agent_routes_declare_agents_use() -> None:
    """FR-31: the agent routes check `agents:use` (not merely some permission), the answers to a
    plan of the Analyst (spec 012, FR-1) and the usable models
    of an agent included (spec 003, AC-14). Opening a citation of a conversation (spec 004, FR-49:
    the conversation's ownership is checked by the route) checks `configured_agents:use`, which a
    Guest has too (spec 009, ADR-0012)."""
    agent_routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    for name in ("list_agents", "invoke_agent", "stream_agent", "list_agent_models"):
        assert declared_permissions(agent_routes[name].dependant) == {"agents:use"}, name
    analyses = {r.name: r for r in agent_routes.values() if r.path.startswith("/api/analyses")}
    assert set(analyses) == {"approve_analysis", "refuse_analysis", "stop_analysis"}
    for name, route in analyses.items():
        assert declared_permissions(route.dependant) == {"agents:use"}, name
    of_missions = {
        r.name: r
        for r in agent_routes.values()
        if r.path.startswith("/api/missions") and r.name not in MISSION_EMAIL_ROUTES
    }
    assert len(of_missions) == 13
    for name, route in of_missions.items():
        # Spec 036: a workbook is a file made from a result.
        expected = "results:download" if name == "download_workbook" else "agents:use"
        assert declared_permissions(route.dependant) == {expected}, name
    assert declared_permissions(agent_routes["my_activity"].dependant) == {"agents:use"}  # 064
    regular = [r for r in agent_routes.values() if r.path.startswith("/api/regular-tasks")]
    assert len(regular) == 5  # spec 063
    assert all(declared_permissions(route.dependant) == {"agents:use"} for route in regular)
    citation = agent_routes["open_citation"]
    assert (set(citation.methods), citation.path) == (
        {"GET"},
        "/api/conversations/{conversation_id}/messages/{message_id}/citations/{n}",
    )
    assert declared_permissions(citation.dependant) == {"configured_agents:use"}


def test_model_routes_declare_expected_permissions() -> None:
    """AC-14 (FR-13, spec 003): reading the catalog and the rules needs `models:read`, changing
    the rules `models:manage` (each one exactly, not merely some permission)."""
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    expected = {
        "get_organization_models": ("GET", "/api/organization/models", {"models:read"}),
        "update_organization_models": ("PUT", "/api/organization/models", {"models:manage"}),
    }
    for name, (method, path, permissions) in expected.items():
        route = routes[name]
        assert (set(route.methods), route.path) == ({method}, path), name
        assert declared_permissions(route.dependant) == permissions, name


# Spec 004: the 17 new routes of the plan (« Contrat API », « Routes nouvelles »), completed by each
# task that added one: the 16 routes of the knowledge bases and the opening of a citation (T051).
# name -> (method, path, permissions declared, `administer` path open)
KNOWLEDGE_BASE_ROUTES: dict[str, tuple[str, str, set[str], bool]] = {
    "list_my_knowledge_bases": ("GET", "/api/knowledge-bases", {"knowledge_bases:use"}, False),
    "create_knowledge_base": ("POST", "/api/knowledge-bases", {"knowledge_bases:use"}, False),
    "get_knowledge_base": (
        "GET",
        "/api/knowledge-bases/{kb_id}",
        {"knowledge_bases:use", "kb:read"},
        False,
    ),
    "rename_knowledge_base": (
        "PATCH",
        "/api/knowledge-bases/{kb_id}",
        {"knowledge_bases:use", "kb:manage"},
        False,
    ),
    # FR-10: the administration view, declared before `/{kb_id}` (T025).
    "list_knowledge_bases_for_administration": (
        "GET",
        "/api/knowledge-bases/administration",
        {"knowledge_bases:administer"},
        False,
    ),
    # FR-11, FR-55: also open to `knowledge_bases:administer`, member or not (T025).
    "change_knowledge_base_level": (
        "PUT",
        "/api/knowledge-bases/{kb_id}/level",
        {"knowledge_bases:use", "kb:manage"},
        True,
    ),
    "delete_knowledge_base": (
        "DELETE",
        "/api/knowledge-bases/{kb_id}",
        {"knowledge_bases:use", "kb:manage"},
        True,
    ),
    "list_knowledge_base_members": (
        "GET",
        "/api/knowledge-bases/{kb_id}/members",
        {"knowledge_bases:use", "kb:read"},
        False,
    ),
    # FR-11, FR-12: `knowledge_bases:administer` designates a base Owner or adds oneself only
    # (`authz.can_manage_kb_member`, checked by the service once the target is known).
    "add_knowledge_base_member": (
        "POST",
        "/api/knowledge-bases/{kb_id}/members",
        {"knowledge_bases:use", "kb:manage"},
        True,
    ),
    "change_knowledge_base_member_role": (
        "PUT",
        "/api/knowledge-bases/{kb_id}/members/{user_id}",
        {"knowledge_bases:use", "kb:manage"},
        True,
    ),
    # T027: one file per request, raw body; « administer » never uploads (FR-13).
    "upload_document": (
        "POST",
        "/api/knowledge-bases/{kb_id}/documents",
        {"knowledge_bases:use", "kb:write"},
        False,
    ),
    # Spec 047: the copy of a file of one's own conversation, by the same gate as an upload.
    "keep_attachment": (
        "POST",
        "/api/knowledge-bases/{kb_id}/documents/from-attachment",
        {"knowledge_bases:use", "kb:write"},
        False,
    ),
    # T029: the documents of a base; « administer » never reads nor deletes them (FR-13).
    "list_documents": (
        "GET",
        "/api/knowledge-bases/{kb_id}/documents",
        {"knowledge_bases:use", "kb:read"},
        False,
    ),
    "delete_document": (
        "DELETE",
        "/api/knowledge-bases/{kb_id}/documents/{document_id}",
        {"knowledge_bases:use", "kb:write"},
        False,
    ),
    "download_original": (
        "GET",
        "/api/knowledge-bases/{kb_id}/documents/{document_id}/original",
        {"knowledge_bases:use", "kb:read"},
        False,
    ),
    # T040: a request on several bases declares `knowledge_bases:use`; each base is then checked
    # for `kb:read` by `knowledge_bases.require_readable` (FR-40), declared before `/{kb_id}`.
    "search_knowledge_bases": (
        "POST",
        "/api/knowledge-bases/search",
        {"knowledge_bases:use"},
        False,
    ),
    # AC-18: removing a member is never an administrator's action.
    "remove_knowledge_base_member": (
        "DELETE",
        "/api/knowledge-bases/{kb_id}/members/{user_id}",
        {"knowledge_bases:use", "kb:manage"},
        False,
    ),
    # T051 (FR-49): the conversation must be the user's, and the base of the passage readable now
    # (checked by the service at each opening, plan « Note après T052 »).
    # Spec 048: the calculation of an answer, like its citations.
    **{
        f"get_answer_calculation{name}": (
            "GET",
            "/api/conversations/{conversation_id}/messages/{message_id}/calculations/{n}" + path,
            {"configured_agents:use"},
            False,
        )
        for name, path in (("", ""), ("_rows", "/rows/{row}"), ("_left_out", "/left-out"))
    },
    "open_citation": (
        "GET",
        "/api/conversations/{conversation_id}/messages/{message_id}/citations/{n}",
        {"configured_agents:use"},
        False,
    ),
}


# Spec 006 (plan « Contrat API »): the routes of the Drive mounts of a base, completed by each task
# that adds one. « administer » never opens them: managing a base gives neither the right to
# mount a folder nor the right to read (FR-16).
DRIVE_MOUNT_ROUTES: dict[str, tuple[str, str, set[str], bool]] = {
    "list_drive_mounts": (
        "GET",
        "/api/knowledge-bases/{kb_id}/drive-mounts",
        {"knowledge_bases:use", "kb:read"},
        False,
    ),
    "create_drive_mount": (
        "POST",
        "/api/knowledge-bases/{kb_id}/drive-mounts",
        {"knowledge_bases:use", "kb:write"},
        False,
    ),
    "delete_drive_mount": (
        "DELETE",
        "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}",
        {"knowledge_bases:use", "kb:write"},
        False,
    ),
    "sync_drive_mount": (
        "POST",
        "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/sync",
        {"knowledge_bases:use", "kb:write"},
        False,
    ),
    "take_over_drive_mount": (
        "POST",
        "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/takeover",
        {"knowledge_bases:use", "kb:write"},
        False,
    ),
    "list_drive_files": (
        "GET",
        "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/files",
        {"knowledge_bases:use", "kb:read"},
        False,
    ),
    "open_in_drive": (
        "GET",
        "/api/knowledge-bases/{kb_id}/documents/{document_id}/drive-link",
        {"knowledge_bases:use", "kb:read"},
        False,
    ),
}


# Spec 006: the routes of one's own Drive connection. Personal: a session is enough, except to
# connect and to browse, which need `drive:connect` in an organization, whichever is active.
PERSONAL_DRIVE_ROUTES: dict[str, tuple[str, str, set[str]]] = {
    "get_drive_connection": ("GET", "/api/drive/connection", {"drive:manage_own"}),
    "disconnect_drive": ("DELETE", "/api/drive/connection", {"drive:manage_own"}),
    "start_drive_authorization": ("POST", "/api/drive/authorizations", {"drive:connect"}),
    "authorize_drive": ("GET", "/api/drive/authorize", {"drive:manage_own"}),
    "drive_callback": ("GET", "/api/drive/callback", {"drive:manage_own"}),
    "list_drive_folders": ("GET", "/api/drive/folders", {"drive:connect"}),
    "browse_drive_files": ("GET", "/api/drive/files", {"drive:connect"}),  # spec 053
    # spec 022: the authorization to send a result to Google, personal as well (plan P2)
    "get_drive_export_connection": ("GET", "/api/drive/export-connection", {"drive:manage_own"}),
    "remove_drive_export_connection": (
        "DELETE",
        "/api/drive/export-connection",
        {"drive:manage_own"},
    ),
    "start_drive_export_authorization": (
        "POST",
        "/api/drive/export-authorizations",
        {"drive:manage_own"},
    ),
    "authorize_drive_export": ("GET", "/api/drive/export-authorize", {"drive:manage_own"}),
    "get_mail_connection": ("GET", "/api/drive/mail-connection", {"drive:manage_own"}),
    "remove_mail_connection": ("DELETE", "/api/drive/mail-connection", {"drive:manage_own"}),
    "start_mail_authorization": ("POST", "/api/drive/mail-authorizations", {"mail:connect"}),
    "authorize_mail": ("GET", "/api/drive/mail-authorize", {"drive:manage_own"}),
    # Spec 029: the same for one's calendar.
    "get_calendar_connection": ("GET", "/api/drive/calendar-connection", {"drive:manage_own"}),
    "remove_calendar_connection": (
        "DELETE",
        "/api/drive/calendar-connection",
        {"drive:manage_own"},
    ),
    "start_calendar_authorization": (
        "POST",
        "/api/drive/calendar-authorizations",
        {"calendar:connect"},
    ),
    "authorize_calendar": ("GET", "/api/drive/calendar-authorize", {"drive:manage_own"}),
    # Spec 041: the same for sending an email.
    "get_mail_sending_connection": (
        "GET",
        "/api/drive/mail-sending-connection",
        {"drive:manage_own"},
    ),
    "remove_mail_sending_connection": (
        "DELETE",
        "/api/drive/mail-sending-connection",
        {"drive:manage_own"},
    ),
    "start_mail_sending_authorization": (
        "POST",
        "/api/drive/mail-sending-authorizations",
        {"mail:send"},
    ),
    "authorize_mail_sending": ("GET", "/api/drive/mail-sending-authorize", {"drive:manage_own"}),
}


# Spec 009 (plan « Contrat API »): the routes of the configured agents, completed by each task that
# adds one. Every route of one agent goes through `require_agent`: `configured_agents:use`, then the
# action on that agent.
CONFIGURED_AGENT_ROUTES: dict[str, tuple[str, str, set[str]]] = {
    "list_configured_agents": ("GET", "/api/configured-agents", {"configured_agents:use"}),
    "create_configured_agent": ("POST", "/api/configured-agents", {"configured_agents:create"}),
    "get_configured_agent": (
        "GET",
        "/api/configured-agents/{agent_id}",
        {"configured_agents:use", "agent:manage"},
    ),
    "update_configured_agent": (
        "PATCH",
        "/api/configured-agents/{agent_id}",
        {"configured_agents:use", "agent:manage"},
    ),
    "list_configured_agents_for_administration": (
        "GET",
        "/api/configured-agents/administration",
        {"configured_agents:administer"},
    ),
    "delete_configured_agent": (
        "DELETE",
        "/api/configured-agents/{agent_id}",
        {"configured_agents:use", "agent:delete"},
    ),
    "assign_configured_agent_owner": (
        "PUT",
        "/api/configured-agents/{agent_id}/owner",
        {"configured_agents:use", "agent:assign_owner"},
    ),
    "share_configured_agent": (
        "POST",
        "/api/configured-agents/{agent_id}/shares",
        {"configured_agents:use", "agent:manage"},
    ),
    "unshare_configured_agent": (
        "DELETE",
        "/api/configured-agents/{agent_id}/shares/{user_id}",
        {"configured_agents:use", "agent:manage"},
    ),
    # Spec 017: the file that starts a conversation with the agent.
    "upload_first_agent_attachment": (
        "POST",
        "/api/configured-agents/{agent_id}/attachments",
        {"attachments:add", "configured_agents:use", "agent:run"},
    ),
    "take_first_agent_public_file": (  # spec 051
        "POST",
        "/api/configured-agents/{agent_id}/attachments/public",
        {"attachments:add", "configured_agents:use", "agent:run"},
    ),
    "take_first_agent_data": (  # spec 052
        "POST",
        "/api/configured-agents/{agent_id}/attachments/data",
        {"attachments:add", "configured_agents:use", "agent:run"},
    ),
    "take_first_agent_drive_file": (  # spec 053: and `drive:connect`, checked with the database
        "POST",
        "/api/configured-agents/{agent_id}/attachments/drive",
        {"attachments:add", "configured_agents:use", "agent:run"},
    ),
    # Spec 015: the draft, its trial, the versions and the copy, for the owner of the agent alone.
    "save_configured_agent_draft": (
        "PUT",
        "/api/configured-agents/{agent_id}/draft",
        {"configured_agents:use", "agent:manage"},
    ),
    "discard_configured_agent_draft": (
        "DELETE",
        "/api/configured-agents/{agent_id}/draft",
        {"configured_agents:use", "agent:manage"},
    ),
    "delete_configured_agent_trial": (
        "DELETE",
        "/api/configured-agents/{agent_id}/draft/trial",
        {"configured_agents:use", "agent:manage"},
    ),
    "list_configured_agent_draft_models": (
        "GET",
        "/api/configured-agents/{agent_id}/draft/models",
        {"configured_agents:use", "agent:manage"},
    ),
    "stream_configured_agent_trial": (
        "POST",
        "/api/configured-agents/{agent_id}/draft/stream",
        {"configured_agents:use", "agent:manage"},
    ),
    "publish_configured_agent": (
        "POST",
        "/api/configured-agents/{agent_id}/publish",
        {"configured_agents:use", "agent:manage"},
    ),
    "duplicate_configured_agent": (
        "POST",
        "/api/configured-agents/{agent_id}/duplicate",
        {"configured_agents:use", "agent:manage"},
    ),
    "list_configured_agent_versions": (
        "GET",
        "/api/configured-agents/{agent_id}/versions",
        {"configured_agents:use", "agent:manage"},
    ),
    "get_configured_agent_version": (
        "GET",
        "/api/configured-agents/{agent_id}/versions/{number}",
        {"configured_agents:use", "agent:manage"},
    ),
    "delete_configured_agent_version": (
        "DELETE",
        "/api/configured-agents/{agent_id}/versions/{number}",
        {"configured_agents:use", "agent:manage"},
    ),
    "restore_configured_agent_version": (
        "POST",
        "/api/configured-agents/{agent_id}/versions/{number}/restore",
        {"configured_agents:use", "agent:manage"},
    ),
    "add_favorite_agent": (
        "PUT",
        "/api/configured-agents/{agent_id}/favorite",
        {"configured_agents:use", "agent:run"},
    ),
    "remove_favorite_agent": (
        "DELETE",
        "/api/configured-agents/{agent_id}/favorite",
        {"configured_agents:use", "agent:run"},
    ),
    # Declared in `routes/agents.py`, with the only caller of `decide`.
    "list_configured_agent_models": (
        "GET",
        "/api/configured-agents/{agent_id}/models",
        {"configured_agents:use", "agent:run"},
    ),
    "stream_configured_agent": (
        "POST",
        "/api/configured-agents/{agent_id}/stream",
        {"configured_agents:use", "agent:run"},
    ),
}


def test_configured_agent_routes_declare_expected_permissions() -> None:
    """Spec 009 (FR-21): every route under `/configured-agents` exists and declares exactly its
    permissions."""
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    assert {
        name
        for name, route in routes.items()
        if name is not None and route.path.startswith("/api/configured-agents")
    } == set(CONFIGURED_AGENT_ROUTES)
    for name, (method, path, permissions) in CONFIGURED_AGENT_ROUTES.items():
        route = routes[name]
        assert (set(route.methods), route.path) == ({method}, path), name
        assert declared_permissions(route.dependant) == permissions, name


# Spec 018 and spec 020 (plan « Contrat API »): completed by each task that adds or moves one. Those
# of one workflow go through `require_workflow`: `workflows:use`, then the action on that workflow.
# Without an action, the route only ever reaches the workflows of the person who asks.
WORKFLOW_ROUTES: dict[str, tuple[str, str, set[str]]] = {
    "list_workflows": ("GET", "/api/workflows", {"workflows:use"}),
    "create_workflow": ("POST", "/api/workflows", {"workflows:use"}),
    "get_workflow": (
        "GET",
        "/api/workflows/{workflow_id}",
        {"workflows:use", "workflow:manage"},
    ),
    "update_workflow": (
        "PUT",
        "/api/workflows/{workflow_id}",
        {"workflows:use", "workflow:manage"},
    ),
    "delete_workflow": (
        "DELETE",
        "/api/workflows/{workflow_id}",
        {"workflows:use", "workflow:delete"},
    ),
    # The administration view, declared before `/{workflow_id}`.
    "list_workflows_for_administration": (
        "GET",
        "/api/workflows/administration",
        {"workflows:administer"},
    ),
    "assign_workflow_owner": (
        "PUT",
        "/api/workflows/{workflow_id}/owner",
        {"workflows:use", "workflow:assign_owner"},
    ),
    "set_workflow_sharing": (
        "PUT",
        "/api/workflows/{workflow_id}/sharing",
        {"workflows:use", "workflow:manage"},
    ),
    "share_workflow": (
        "POST",
        "/api/workflows/{workflow_id}/shares",
        {"workflows:use", "workflow:manage"},
    ),
    "unshare_workflow": (
        "DELETE",
        "/api/workflows/{workflow_id}/shares/{user_id}",
        {"workflows:use", "workflow:manage"},
    ),
    "preview_launch": (
        "GET",
        "/api/workflows/{workflow_id}/launch",
        {"workflows:use", "workflow:launch"},
    ),
    "list_workflow_models": (
        "GET",
        "/api/workflows/{workflow_id}/models",
        {"workflows:use", "workflow:launch"},
    ),
    "launch_workflow": (
        "POST",
        "/api/workflows/{workflow_id}/runs",
        {"workflows:use", "workflow:launch"},
    ),
}


def test_workflow_routes_declare_expected_permissions() -> None:
    """Spec 020 (FR-4): every route under `/workflows` exists and declares exactly its
    permissions."""
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    assert {
        name
        for name, route in routes.items()
        if name is not None and route.path.startswith("/api/workflows")
    } == set(WORKFLOW_ROUTES)
    for name, (method, path, permissions) in WORKFLOW_ROUTES.items():
        route = routes[name]
        assert (set(route.methods), route.path) == ({method}, path), name
        assert declared_permissions(route.dependant) == permissions, name


def test_workflow_proposal_routes_declare_expected_permissions() -> None:
    """Spec 021 (FR-18): both routes, and no other, for whoever may create a workflow."""
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    found = {
        name: (set(route.methods), route.path, declared_permissions(route.dependant))
        for name, route in routes.items()
        if name is not None and route.path.startswith("/api/workflow-proposals")
    }
    path = "/api/workflow-proposals"
    assert found == {
        "workflow_proposal_options": ({"GET"}, f"{path}/options", {"workflows:use"}),
        "request_workflow_proposal": ({"POST"}, path, {"workflows:use"}),
    }


def test_drive_routes_declare_expected_permissions() -> None:
    """AC-57 (FR-55): every route of the Drive connector exists and declares exactly its
    permission; those of a base are checked with the routes of the bases (below)."""
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    personal = {
        name
        for name, route in routes.items()
        if name is not None and route.path.startswith("/api/drive/")
    }
    assert personal == set(PERSONAL_DRIVE_ROUTES)
    for name, (method, path, permissions) in PERSONAL_DRIVE_ROUTES.items():
        route = routes[name]
        assert (set(route.methods), route.path) == ({method}, path), name
        assert declared_permissions(route.dependant) == permissions, name
    with_drive = {
        name
        for name, route in routes.items()
        if name is not None and ("/drive-mounts" in route.path or "/drive-link" in route.path)
    }
    assert with_drive == set(DRIVE_MOUNT_ROUTES)


# Spec 022 (plan P3, P6): the sending of a result to Google, and the organization's setting.
RESULT_EXPORT_ROUTES: dict[str, tuple[str, str, set[str]]] = {
    "check_result_export": (
        "GET",
        "/api/workflow-runs/{run_id}/exports/check",
        {"results:export"},
    ),
    "export_result": ("POST", "/api/workflow-runs/{run_id}/exports", {"results:export"}),
    # Spec 044: that of a Mission.
    "check_mission_export": (
        "GET",
        "/api/conversations/{conversation_id}/messages/{message_id}/exports/check",
        {"results:export"},
    ),
    "export_mission_result": (
        "POST",
        "/api/conversations/{conversation_id}/messages/{message_id}/exports",
        {"results:export"},
    ),
    "set_result_export": ("PUT", "/api/organization/result-export", {"results:manage_export"}),
}


def test_result_export_routes_declare_expected_permissions() -> None:
    """Spec 022 (FR-14, FR-15): sending needs `results:export` only (not `workflows:use`), the
    setting `results:manage_export`; no other route under `/exports` or `/result-export`."""
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    found = {
        name
        for name, route in routes.items()
        if name is not None and ("/exports" in route.path or "/result-export" in route.path)
    }
    assert found == set(RESULT_EXPORT_ROUTES)
    for name, (method, path, permissions) in RESULT_EXPORT_ROUTES.items():
        route = routes[name]
        assert (set(route.methods), route.path) == ({method}, path), name
        assert declared_permissions(route.dependant) == permissions, name


# Spec 036 (plan P8): a result as a file, and the organization's setting.
RESULT_FILE_ROUTES: dict[str, tuple[str, str, set[str]]] = {
    "check_result_file": (
        "GET",
        "/api/conversations/{conversation_id}/messages/{message_id}/file",
        {"results:download"},
    ),
    "download_result_file": (
        "POST",
        "/api/conversations/{conversation_id}/messages/{message_id}/file",
        {"results:download"},
    ),
    "check_run_file": ("GET", "/api/workflow-runs/{run_id}/file", {"results:download"}),
    "download_run_file": ("POST", "/api/workflow-runs/{run_id}/file", {"results:download"}),
    "download_workbook": ("GET", "/api/missions/{mission_id}/workbook", {"results:download"}),
    "set_result_files": ("PUT", "/api/organization/result-files", {"results:manage_export"}),
}


def test_result_file_routes_declare_expected_permissions() -> None:
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    ends = ("/file", "/workbook", "/result-files")
    assert {n for n, r in routes.items() if n and r.path.endswith(ends)} == set(RESULT_FILE_ROUTES)
    for name, (method, path, permissions) in RESULT_FILE_ROUTES.items():
        route = routes[name]
        assert (set(route.methods), route.path) == ({method}, path), name
        assert declared_permissions(route.dependant) == permissions, name


def test_mail_setting_declares_expected_permission() -> None:
    routes = {route.name: route for route in iter_route_contexts(real_app().routes)}
    route = routes["set_mail_access"]
    assert (set(route.methods), route.path) == ({"PUT"}, "/api/organization/mail-access")
    assert declared_permissions(route.dependant) == {"mail:manage"}
    route = routes["set_calendar_access"]
    assert (set(route.methods), route.path) == ({"PUT"}, "/api/organization/calendar-access")
    assert declared_permissions(route.dependant) == {"calendar:manage"}
    for name, method in (("get_mail_sending", "GET"), ("set_mail_sending", "PUT")):  # spec 041
        route = routes[name]
        assert (set(route.methods), route.path) == ({method}, "/api/organization/mail-sending")
        assert declared_permissions(route.dependant) == {"mail:manage_sending"}


# Spec 041 (plan « Contrat »): what changes the emails or lets one leave needs the right to send.
MISSION_EMAIL_ROUTES: dict[str, tuple[str, str, set[str]]] = {
    "get_mission_emails": ("GET", "", {"agents:use"}),
    "correct_mission_email": ("PUT", "/messages/{n}", {"mail:send"}),
    "remove_mission_email": ("DELETE", "/messages/{n}", {"mail:send"}),
    "confirm_mission_emails": ("POST", "/send", {"mail:send"}),
    "send_next_mission_email": ("POST", "/next", {"mail:send"}),
    "stop_mission_emails": ("POST", "/stop", {"agents:use"}),
}


def test_mission_email_routes_declare_expected_permissions() -> None:
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    prefix = "/api/missions/{mission_id}/emails"
    found = {name for name, r in routes.items() if name and r.path.startswith(prefix)}
    assert found == set(MISSION_EMAIL_ROUTES)
    for name, (method, path, permissions) in MISSION_EMAIL_ROUTES.items():
        route = routes[name]
        assert (set(route.methods), route.path) == ({method}, f"{prefix}{path}"), name
        assert declared_permissions(route.dependant) == permissions, name


# Spec 045 (ADR-0035): a rule needs the permission to send; ending those of others, to manage it.
EMAIL_RULE_ROUTES: dict[str, tuple[str, str, str]] = {
    "list_email_rules": ("GET", "/api/email-rules", "mail:send"),
    "get_email_rule_draft": ("GET", "/api/email-rules/draft", "mail:send"),
    "try_email_rule": ("POST", "/api/email-rules/trial", "mail:send"),
    "activate_email_rule": ("POST", "/api/email-rules", "mail:send"),
    "stop_email_rules": ("POST", "/api/email-rules/stop-all", "mail:send"),
    "stop_email_rule": ("DELETE", "/api/email-rules/{rule_id}", "mail:send"),
    "list_organization_rules": ("GET", "/api/organization/mail-rules", "mail:manage_sending"),
    "set_mail_rules": ("PUT", "/api/organization/mail-rules", "mail:manage_sending"),
    "stop_organization_rules": (
        "POST",
        "/api/organization/mail-rules/stop-all",
        "mail:manage_sending",
    ),
}


def test_email_rule_routes_declare_expected_permissions() -> None:
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    found = {
        n for n, r in routes.items() if n and ("email-rules" in r.path or "mail-rules" in r.path)
    }
    assert found == set(EMAIL_RULE_ROUTES)
    for name, (method, path, permission) in EMAIL_RULE_ROUTES.items():
        assert (set(routes[name].methods), routes[name].path) == ({method}, path), name
        assert declared_permissions(routes[name].dependant) == {permission}, name


# Spec 042 (ADR-0027): the setting and the sites are those of the organization, with the session.
COPILOT_SETTING_ROUTES: dict[str, tuple[str, str]] = {
    "set_copilot_access": ("PUT", "/api/organization/copilot"),
    "get_copilot_sites": ("GET", "/api/organization/copilot/sites"),
    "set_copilot_sites": ("PUT", "/api/organization/copilot/sites"),
    "get_copilot_actions": ("GET", "/api/organization/copilot/actions"),  # spec 043
    "set_copilot_actions": ("PUT", "/api/organization/copilot/actions"),
}


def test_copilot_settings_declare_expected_permission() -> None:
    routes = {route.name: route for route in iter_route_contexts(real_app().routes)}
    found = {n for n, r in routes.items() if n and "/organization/copilot" in r.path}
    assert found == set(COPILOT_SETTING_ROUTES)
    for name, (method, path) in COPILOT_SETTING_ROUTES.items():
        assert (set(routes[name].methods), routes[name].path) == ({method}, path), name
        assert declared_permissions(routes[name].dependant) == {"copilot:manage"}, name


# Spec 037: the web, off until a manager says otherwise.
WEB_SETTING_ROUTES = {"get_web_settings": "GET", "set_web_settings": "PUT"}


def test_web_settings_declare_expected_permission() -> None:
    routes = {route.name: route for route in iter_route_contexts(real_app().routes)}
    assert {n for n, r in routes.items() if n and r.path.endswith("/web")} == set(
        WEB_SETTING_ROUTES
    )
    for name, method in WEB_SETTING_ROUTES.items():
        assert (set(routes[name].methods), routes[name].path) == ({method}, "/api/organization/web")
        assert declared_permissions(routes[name].dependant) == {"web:manage"}, name


# Spec 051: the applications, and the public data that a person adds to a discussion.
PUBLIC_DATA_ROUTES: dict[str, tuple[str, str, str]] = {
    "list_applications": ("GET", "/api/applications", "agents:use"),
    "get_public_data_status": ("GET", "/api/public-data/status", "attachments:add"),
    "search_public_data": ("POST", "/api/public-data/search", "attachments:add"),
    "get_public_dataset": ("GET", "/api/public-data/datasets/{dataset_id}", "attachments:add"),
    "preview_public_file": ("GET", "/api/public-data/files/{file_id}/preview", "attachments:add"),
    "get_public_data_setting": ("GET", "/api/organization/public-data", "web:manage"),
    "set_public_data_setting": ("PUT", "/api/organization/public-data", "web:manage"),
    "take_public_file": (
        "POST",
        "/api/conversations/{conversation_id}/attachments/public",
        "attachments:add",
    ),
    "take_first_public_file": ("POST", "/api/agents/rag/attachments/public", "attachments:add"),
}


def test_public_data_routes_declare_expected_permission() -> None:
    routes = {route.name: route for route in iter_route_contexts(real_app().routes)}
    for name, (method, path, permission) in PUBLIC_DATA_ROUTES.items():
        assert (set(routes[name].methods), routes[name].path) == ({method}, path), name
        assert declared_permissions(routes[name].dependant) == {permission}, name


# Spec 052: the databases of the organization. To use one, what is asked to attach a file; to
# connect one, a permission of its own.
_DATA = "/api/data-sources"
DATA_ROUTES: dict[str, tuple[str, str, str]] = {
    "list_data_sources": ("GET", _DATA, "attachments:add"),
    "preview_data": ("POST", _DATA + "/{source_id}/preview", "attachments:add"),
    "take_data": (
        "POST",
        "/api/conversations/{conversation_id}/attachments/data",
        "attachments:add",
    ),
    "take_first_data": ("POST", "/api/agents/rag/attachments/data", "attachments:add"),
    "list_data_sources_admin": ("GET", _DATA + "/manage", "data_sources:manage"),
    "create_data_source": ("POST", _DATA, "data_sources:manage"),
    "update_data_source": ("PATCH", _DATA + "/{source_id}", "data_sources:manage"),
    "reconnect_data_source": ("PUT", _DATA + "/{source_id}/connection", "data_sources:manage"),
    "delete_data_source": ("DELETE", _DATA + "/{source_id}", "data_sources:manage"),
    "find_data_tables": ("GET", _DATA + "/{source_id}/tables", "data_sources:manage"),
    "open_data_tables": ("PUT", _DATA + "/{source_id}/tables", "data_sources:manage"),
}


def test_data_source_routes_declare_expected_permission() -> None:
    routes = {route.name: route for route in iter_route_contexts(real_app().routes)}
    ours = {name for name, route in routes.items() if route.path.startswith(_DATA)}
    assert ours == {name for name, (_, path, _p) in DATA_ROUTES.items() if path.startswith(_DATA)}
    for name, (method, path, permission) in DATA_ROUTES.items():
        assert (set(routes[name].methods), routes[name].path) == ({method}, path), name
        assert declared_permissions(routes[name].dependant) == {permission}, name


# Spec 031: the side of the organization, then the side of the operator, whom no role makes.
SUPPORT_ROUTES: dict[str, tuple[str, str, str]] = {
    "list_open_support": ("GET", "/api/organization/support", "support:read"),
    "list_received_support_requests": (
        "GET",
        "/api/organization/support/requests",
        "support:manage",
    ),
    "replace_support_code": ("PUT", "/api/organization/support/code", "support:manage"),
    "accept_support_request": (
        "POST",
        "/api/organization/support/requests/{request_id}/accept",
        "support:manage",
    ),
    "refuse_support_request": (
        "POST",
        "/api/organization/support/requests/{request_id}/refuse",
        "support:manage",
    ),
    "stop_support_access": (
        "POST",
        "/api/organization/support/requests/{request_id}/stop",
        "support:manage",
    ),
    "list_my_support_requests": ("GET", "/api/support/requests", "support:operate"),
    "ask_for_support": ("POST", "/api/support/requests", "support:operate"),
    "read_support_sheet": (
        "GET",
        "/api/support/requests/{request_id}/sheet/{part}",
        "support:operate",
    ),
}


def test_support_routes_declare_expected_permissions() -> None:
    routes = {route.name: route for route in iter_route_contexts(real_app().routes)}
    assert {n for n, r in routes.items() if n and "/support" in r.path} == set(SUPPORT_ROUTES)
    for name, (method, path, permission) in SUPPORT_ROUTES.items():
        assert (set(routes[name].methods), routes[name].path) == ({method}, path), name
        assert declared_permissions(routes[name].dependant) == {permission}, name


def test_knowledge_base_routes_declare_expected_permissions() -> None:
    """AC-79 (FR-65; plan « Contrat API »): the 17 new routes of spec 004 exist, with the one that
    keeps an attached file (spec 047), no other route
    under `/knowledge-bases` or `/conversations`, and each one declares exactly its permission,
    through `require` or `require_kb`, opening the « administer » path only where the plan says
    so. Spec 006 adds the routes of the Drive mounts, listed apart (`DRIVE_MOUNT_ROUTES`)."""
    assert len(KNOWLEDGE_BASE_ROUTES) == 21
    routes = {r.name: r for r in iter_route_contexts(real_app().routes)}
    base_routes = {
        name
        for name, r in routes.items()
        if r.path.startswith(("/api/knowledge-bases", "/api/conversations"))
    }
    expected = (
        KNOWLEDGE_BASE_ROUTES
        | DRIVE_MOUNT_ROUTES
        | {
            name: (*RESULT_FILE_ROUTES[name], False)
            for name in ("check_result_file", "download_result_file")
        }
        | {
            name: (*RESULT_EXPORT_ROUTES[name], False)
            for name in ("check_mission_export", "export_mission_result")
        }
        | {
            "take_public_file": (  # spec 051
                "POST",
                "/api/conversations/{conversation_id}/attachments/public",
                {"attachments:add"},
                False,
            ),
            "take_data": (  # spec 052
                "POST",
                "/api/conversations/{conversation_id}/attachments/data",
                {"attachments:add"},
                False,
            ),
            "take_drive_file": (  # spec 053
                "POST",
                "/api/conversations/{conversation_id}/attachments/drive",
                {"attachments:add"},
                False,
            ),
            "refresh_attachment": (
                "POST",
                "/api/conversations/{conversation_id}/attachments/{attachment_id}/refresh",
                {"attachments:add"},
                False,
            ),
            "upload_attachment": (
                "POST",
                "/api/conversations/{conversation_id}/attachments",
                {"attachments:add"},
                False,
            ),
            "list_attachments": (
                "GET",
                "/api/conversations/{conversation_id}/attachments",
                {"conversations:manage_own"},
                False,
            ),
            "download_attachment": (
                "GET",
                "/api/conversations/{conversation_id}/attachments/{attachment_id}/original",
                {"conversations:manage_own"},
                False,
            ),
            "delete_attachment": (
                "DELETE",
                "/api/conversations/{conversation_id}/attachments/{attachment_id}",
                {"conversations:manage_own"},
                False,
            ),
            "list_conversations": (
                "POST",
                "/api/conversations/list",
                {"conversations:manage_own"},
                False,
            ),
            "rename_conversation": (
                "PUT",
                "/api/conversations/{conversation_id}/title",
                {"conversations:manage_own"},
                False,
            ),
            "delete_conversation": (
                "DELETE",
                "/api/conversations/{conversation_id}",
                {"conversations:manage_own"},
                False,
            ),
            "delete_conversations": (
                "DELETE",
                "/api/conversations",
                {"conversations:manage_own"},
                False,
            ),
            "read_conversation": (
                "GET",
                "/api/conversations/{conversation_id}",
                {"conversations:manage_own"},
                False,
            ),
            "read_older_exchanges": (
                "GET",
                "/api/conversations/{conversation_id}/exchanges",
                {"conversations:manage_own"},
                False,
            ),
        }
    )
    assert base_routes == set(expected)
    for name, (method, path, permissions, administer) in expected.items():
        route = routes[name]
        assert (set(route.methods), route.path) == ({method}, path), name
        assert declared_permissions(route.dependant) == permissions, name
        assert declares_kb_administer(route.dependant) is administer, name


# --- AC-3 (FR-3): no exposed function writes the model catalog ---

# Closed inventory of the routes with an unsafe method, each one reviewed: none of them adds,
# changes or retires a catalog entry (the catalog is versioned code, `app/core/llm/catalog.py`).
# A new unsafe route makes `test_no_route_writes_the_catalog` fail until it is added here,
# knowingly.
UNSAFE_ROUTES_REVIEWED: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/auth/logout"),
        ("POST", "/api/organizations"),
        ("PATCH", "/api/organization"),
        ("POST", "/api/organization/leave"),
        ("POST", "/api/organization/deletion"),
        ("DELETE", "/api/organization/deletion"),
        # Spec 031: the support access, its code and the decisions about it.
        ("PUT", "/api/organization/support/code"),
        ("POST", "/api/organization/support/requests/{request_id}/accept"),
        ("POST", "/api/organization/support/requests/{request_id}/refuse"),
        ("POST", "/api/organization/support/requests/{request_id}/stop"),
        ("POST", "/api/support/requests"),
        ("PATCH", "/api/organization/members/{user_id}"),
        ("DELETE", "/api/organization/members/{user_id}"),
        ("POST", "/api/organization/invitations"),
        ("DELETE", "/api/organization/invitations/{invitation_id}"),
        ("POST", "/api/invitations/{invitation_id}/accept"),
        ("POST", "/api/invitations/{invitation_id}/decline"),
        ("PUT", "/api/organization/models"),  # the organization's rules, never the catalog
        ("POST", "/api/agents/{name}/invoke"),
        ("POST", "/api/agents/{name}/stream"),
        ("POST", "/api/photo-readings"),  # spec 048: a photo read by a model, never the catalog
        # Spec 049: the assistant that a person is making, never the catalog.
        ("POST", "/api/agent-guide"),
        ("DELETE", "/api/agent-guide"),
        ("POST", "/api/agent-guide/answers"),
        ("POST", "/api/agent-guide/back"),
        ("PUT", "/api/agent-guide/draft"),
        ("POST", "/api/agent-guide/agent"),
        ("PUT", "/api/configured-agents/{agent_id}/favorite"),  # spec 050: a mark of the person
        ("DELETE", "/api/configured-agents/{agent_id}/favorite"),
        ("POST", "/api/choices"),  # spec 038: it names a model of the catalog, never changes it
        # Spec 040: a request and what the person opened, never the catalog.
        ("POST", "/api/forge/answers"),
        ("POST", "/api/forge/actions"),
        # Spec 039: a method of a person, never the catalog.
        ("POST", "/api/methods/variables"),
        ("POST", "/api/methods"),
        ("PUT", "/api/methods/{workflow_id}"),
        ("POST", "/api/methods/{workflow_id}/launch"),
        # spec 004: knowledge bases and their members, never the catalog
        ("POST", "/api/knowledge-bases"),
        ("PATCH", "/api/knowledge-bases/{kb_id}"),
        ("PUT", "/api/knowledge-bases/{kb_id}/level"),
        ("DELETE", "/api/knowledge-bases/{kb_id}"),
        ("POST", "/api/knowledge-bases/{kb_id}/members"),
        ("PUT", "/api/knowledge-bases/{kb_id}/members/{user_id}"),
        ("DELETE", "/api/knowledge-bases/{kb_id}/members/{user_id}"),
        ("POST", "/api/knowledge-bases/{kb_id}/documents"),  # a document, never the catalog
        ("POST", "/api/knowledge-bases/{kb_id}/documents/from-attachment"),  # the same (047)
        ("DELETE", "/api/knowledge-bases/{kb_id}/documents/{document_id}"),
        ("POST", "/api/knowledge-bases/search"),  # reads passages, writes the usage log only
        # spec 006: the person's own Drive connection, never the catalog
        ("POST", "/api/drive/authorizations"),
        ("DELETE", "/api/drive/connection"),
        # spec 006: the Drive folders mounted on a base, never the catalog
        ("POST", "/api/knowledge-bases/{kb_id}/drive-mounts"),
        ("DELETE", "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}"),
        ("POST", "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/sync"),
        ("POST", "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/takeover"),
        # spec 009: configured agents, which name a model of the catalog and never change it
        ("POST", "/api/configured-agents"),
        ("PATCH", "/api/configured-agents/{agent_id}"),
        ("DELETE", "/api/configured-agents/{agent_id}"),
        ("PUT", "/api/configured-agents/{agent_id}/owner"),
        ("POST", "/api/configured-agents/{agent_id}/shares"),
        ("DELETE", "/api/configured-agents/{agent_id}/shares/{user_id}"),
        ("POST", "/api/configured-agents/{agent_id}/stream"),
        # Spec 015: the model of a draft or of a version is an id of the catalogue, never an entry.
        ("PUT", "/api/configured-agents/{agent_id}/draft"),
        ("DELETE", "/api/configured-agents/{agent_id}/draft"),
        ("DELETE", "/api/configured-agents/{agent_id}/draft/trial"),
        ("POST", "/api/configured-agents/{agent_id}/draft/stream"),
        ("POST", "/api/configured-agents/{agent_id}/publish"),
        ("POST", "/api/configured-agents/{agent_id}/duplicate"),
        ("DELETE", "/api/configured-agents/{agent_id}/versions/{number}"),
        ("POST", "/api/configured-agents/{agent_id}/versions/{number}/restore"),
        # spec 012: the answers to a plan, whose model was decided before; no body names one
        ("POST", "/api/analyses/{analysis_id}/approve"),
        ("POST", "/api/analyses/{analysis_id}/refuse"),
        ("POST", "/api/analyses/{analysis_id}/stop"),
        # spec 033: the same for a Mission; the body names the offer that was shown
        ("POST", "/api/missions/{mission_id}/approve"),
        ("POST", "/api/missions/{mission_id}/refuse"),
        ("POST", "/api/missions/{mission_id}/stop"),
        ("POST", "/api/missions/{mission_id}/seen"),  # spec 059
        ("POST", "/api/missions/{mission_id}/sending"),
        # spec 063: the same plan again, on the models that were agreed to
        ("POST", "/api/regular-tasks"),
        ("PATCH", "/api/regular-tasks/{task_id}"),
        ("DELETE", "/api/regular-tasks/{task_id}"),
        # spec 041: the emails that it prepared, never a model
        ("PUT", "/api/missions/{mission_id}/emails/messages/{n}"),
        ("DELETE", "/api/missions/{mission_id}/emails/messages/{n}"),
        ("POST", "/api/missions/{mission_id}/emails/send"),
        ("POST", "/api/missions/{mission_id}/emails/next"),
        ("POST", "/api/missions/{mission_id}/emails/stop"),
        # Spec 045: a rule reads neither the catalog nor a model.
        ("POST", "/api/email-rules/trial"),
        ("POST", "/api/email-rules"),
        ("POST", "/api/email-rules/stop-all"),
        ("DELETE", "/api/email-rules/{rule_id}"),
        ("PUT", "/api/organization/mail-rules"),
        ("POST", "/api/organization/mail-rules/stop-all"),
        # spec 013: amounts only, never the catalog nor its prices
        ("PUT", "/api/organization/spending/limits"),
        ("PUT", "/api/organization/members/{user_id}/spending-limit"),
        # spec 018: my workflows, which name a model of the catalog and never change it
        ("POST", "/api/workflows"),
        ("PUT", "/api/workflows/{workflow_id}"),
        ("DELETE", "/api/workflows/{workflow_id}"),
        # spec 020: who a workflow is shared with, never the catalog
        ("PUT", "/api/workflows/{workflow_id}/sharing"),
        ("PUT", "/api/workflows/{workflow_id}/owner"),
        ("POST", "/api/workflows/{workflow_id}/shares"),
        ("DELETE", "/api/workflows/{workflow_id}/shares/{user_id}"),
        # their runs, on a model of the catalog
        ("POST", "/api/workflows/{workflow_id}/runs"),
        # spec 021: a proposal, whose body names a model of the catalog and never changes it
        ("POST", "/api/workflow-proposals"),
        ("POST", "/api/workflow-runs/{run_id}/approve"),
        ("POST", "/api/workflow-runs/{run_id}/refuse"),
        ("POST", "/api/workflow-runs/{run_id}/stop"),
        # spec 022: the person's own authorization to send a result to Google, never the catalog
        ("POST", "/api/drive/export-authorizations"),
        ("DELETE", "/api/drive/export-connection"),
        ("POST", "/api/drive/mail-authorizations"),
        ("DELETE", "/api/drive/mail-connection"),
        ("POST", "/api/drive/calendar-authorizations"),  # spec 029
        ("DELETE", "/api/drive/calendar-connection"),
        ("POST", "/api/drive/mail-sending-authorizations"),  # spec 041
        ("DELETE", "/api/drive/mail-sending-connection"),
        ("PUT", "/api/organization/mail-sending"),
        # the sending of a result (its body: a sealed result, never a model), and the setting
        ("POST", "/api/workflow-runs/{run_id}/exports"),
        ("POST", "/api/conversations/{conversation_id}/messages/{message_id}/exports"),  # spec 044
        ("PUT", "/api/organization/result-export"),
        # Spec 036: a result as a file (never a model), and the setting.
        ("POST", "/api/conversations/{conversation_id}/messages/{message_id}/file"),
        ("POST", "/api/workflow-runs/{run_id}/file"),
        ("PUT", "/api/organization/result-files"),
        ("PUT", "/api/organization/mail-access"),
        ("PUT", "/api/organization/calendar-access"),  # spec 029
        # Spec 042: the browser copilot (its links, its setting), never the model catalog.
        ("POST", "/api/copilot/links"),
        ("DELETE", "/api/copilot/links/{link_id}"),
        ("POST", "/api/copilot/claim"),
        ("DELETE", "/api/copilot/link"),
        ("POST", "/api/copilot/models"),
        ("POST", "/api/copilot/ask"),
        ("POST", "/api/copilot/choice"),  # spec 040
        ("POST", "/api/copilot/citation"),
        ("POST", "/api/copilot/actions"),  # spec 043
        ("POST", "/api/copilot/actions/done"),
        ("PUT", "/api/organization/copilot"),
        ("PUT", "/api/organization/web"),  # spec 037
        ("PUT", "/api/organization/public-data"),  # spec 051
        ("POST", "/api/public-data/search"),
        ("POST", "/api/conversations/{conversation_id}/attachments/public"),
        ("POST", "/api/agents/rag/attachments/public"),
        ("POST", "/api/configured-agents/{agent_id}/attachments/public"),
        ("POST", "/api/data-sources"),  # spec 052
        ("PATCH", "/api/data-sources/{source_id}"),
        ("DELETE", "/api/data-sources/{source_id}"),
        ("PUT", "/api/data-sources/{source_id}/connection"),
        ("PUT", "/api/data-sources/{source_id}/tables"),
        ("POST", "/api/data-sources/{source_id}/preview"),
        ("POST", "/api/conversations/{conversation_id}/attachments/data"),
        ("POST", "/api/agents/rag/attachments/data"),
        ("POST", "/api/configured-agents/{agent_id}/attachments/data"),
        ("POST", "/api/conversations/{conversation_id}/attachments/drive"),  # spec 053
        ("POST", "/api/agents/rag/attachments/drive"),
        ("POST", "/api/configured-agents/{agent_id}/attachments/drive"),
        ("POST", "/api/conversations/{conversation_id}/attachments/{attachment_id}/refresh"),
        ("PUT", "/api/organization/copilot/sites"),
        ("PUT", "/api/organization/copilot/actions"),  # spec 043
        # Spec 024: organization tool servers and a personal confirmation, never the model catalog.
        ("POST", "/api/tool-servers"),
        ("POST", "/api/tool-servers/registry/update"),  # spec 054
        ("POST", "/api/tool-servers/discovery"),  # spec 062
        ("PATCH", "/api/tool-servers/{server_id}"),
        ("DELETE", "/api/tool-servers/{server_id}"),
        ("PUT", "/api/tool-servers/{server_id}/secret"),
        ("DELETE", "/api/tool-servers/{server_id}/secret"),
        ("POST", "/api/tool-servers/{server_id}/refresh"),
        ("PUT", "/api/tool-servers/{server_id}/tools/{tool_name}"),
        ("POST", "/api/tool-servers/{server_id}/authorizations"),  # spec 056
        ("DELETE", "/api/tool-servers/{server_id}/connection"),
        ("POST", "/api/tool-confirmations/{confirmation_id}"),
        ("POST", "/api/conversations/list"),
        ("POST", "/api/conversations/{conversation_id}/attachments"),
        ("POST", "/api/agents/rag/attachments"),
        ("POST", "/api/configured-agents/{agent_id}/attachments"),
        ("DELETE", "/api/conversations/{conversation_id}/attachments/{attachment_id}"),
        ("PUT", "/api/conversations/{conversation_id}/title"),
        ("DELETE", "/api/conversations/{conversation_id}"),
        ("DELETE", "/api/conversations"),
    }
)
RULES_ROUTE = ("PUT", "/api/organization/models")
# Spec 004 (FR-53): the models permitted for confidential bases, a subset of the allowed ones.
# Spec 038 (FR-6): the strength given to three of them.
RULES_FIELDS = frozenset(
    {"allowed_model_ids", "default_model_id", "confidential_model_ids", "ranks"}
)


def catalog_write_findings(app: FastAPI) -> list[str]:
    """What could let a client write the catalog: an unsafe route outside the reviewed inventory,
    a path that mentions the catalog, or a rules body with more than the organization's rules."""
    findings: list[str] = []
    for route in iter_route_contexts(app.routes):
        path = getattr(route, "path", "")
        methods = set(getattr(route, "methods", None) or ())
        if "catalog" in path.lower():
            findings.append(f"path mentions the catalog: {path}")
        for method in sorted(methods & {"POST", "PUT", "PATCH", "DELETE"}):
            if (method, path) not in UNSAFE_ROUTES_REVIEWED:
                findings.append(f"unreviewed unsafe route: {method} {path}")
            if (method, path) == RULES_ROUTE:
                body = route.dependant.body_params
                fields: set[str] = set()
                for param in body:
                    model = param.field_info.annotation
                    fields |= set(getattr(model, "model_fields", {param.alias: None}))
                    if getattr(model, "model_config", {}).get("extra") != "forbid":
                        findings.append(f"{method} {path}: body accepts unknown fields")
                if fields != RULES_FIELDS:
                    findings.append(f"{method} {path}: body fields {sorted(fields)}")
    return findings


def synthetic_catalog_app() -> FastAPI:
    from pydantic import BaseModel

    class RulesWithEntries(BaseModel):
        allowed_model_ids: list[str]
        default_model_id: str
        confidential_model_ids: list[str]
        ranks: dict[str, str]
        entries: list[str]  # would let a client add models

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.put("/api/organization/models", name="rules")
    async def rules(body: RulesWithEntries) -> None: ...

    @app.post("/api/models", name="add_model")
    async def add_model() -> None: ...

    @app.get("/api/catalog", name="read_catalog")
    async def read_catalog() -> None: ...

    @app.post("/api/organization", name="reviewed_method_unreviewed")  # PATCH is reviewed, not POST
    async def reviewed_method_unreviewed() -> None: ...

    return app


def test_catalog_write_finder_flags_synthetic_routes() -> None:
    """The guard below, seen red on a synthetic application first."""
    assert sorted(catalog_write_findings(synthetic_catalog_app())) == sorted(
        [
            "PUT /api/organization/models: body accepts unknown fields",
            "PUT /api/organization/models: body fields "
            "['allowed_model_ids', 'confidential_model_ids', 'default_model_id', 'entries', "
            "'ranks']",
            "unreviewed unsafe route: POST /api/models",
            "path mentions the catalog: /api/catalog",
            "unreviewed unsafe route: POST /api/organization",
        ]
    )


def test_no_route_writes_the_catalog() -> None:
    """AC-3 (FR-3): among the exposed functions, none adds, changes or retires a catalog entry.
    The rules route only takes the organization's allowed models, its default and the models
    permitted for confidential bases (spec 004), and refuses any other field."""
    assert catalog_write_findings(real_app()) == []


def test_raw_body_samples_are_routes_without_json_body() -> None:
    """Each raw-body sample of `tests/route_requests.py` names a real route that takes no JSON
    body model: the sweeps send it its raw sample (spec 004, the upload)."""
    routes = {route.name: route for route in iter_route_contexts(real_app().routes)}
    for name in RAW_BODY_SAMPLES:
        assert name in routes, name
        assert routes[name].dependant.body_params == [], name


def test_exemptions_exist_as_routes() -> None:
    """Each exempted name is a real route: the exemption list cannot hold a stale name that a
    future route could silently take."""
    names = {route.name for route in iter_route_contexts(real_app().routes)}
    assert names >= authz.PUBLIC_ROUTES


PROTECTED = [
    (method, route)
    for route in api_routes()
    if route.name not in authz.PUBLIC_ROUTES | NOT_YET_PROTECTED
    for method in sorted(route.methods)
]


def test_protected_routes_are_found() -> None:
    assert {"auth_session", "auth_logout"} <= {route.name for _, route in PROTECTED}


@pytest.mark.parametrize(
    ("method", "route"), PROTECTED, ids=[f"{m} {r.path}" for m, r in PROTECTED]
)
def test_anonymous_request_to_protected_route_is_401(
    client: TestClient, method: str, route: RouteContext
) -> None:
    """AC-30 (FR-25): without a session, every non-exempted route answers 401, whatever the
    headers and the body."""
    headers = {"X-Organization-Id": str(uuid.uuid4()), "X-CSRF-Token": "anything"}
    response = client.request(method, concrete_path(route.path), **sample_request(route, headers))
    assert response.status_code == 401
    assert response.json() == {"code": "not_authenticated", "message": "Authentication required."}


# --- AC-50 (FR-40): the audit log is append-only for the application ---

APP_DIR = Path(__file__).resolve().parents[2] / "app"
# The table's definition, and the single writer (`services.audit.record`).
AUDIT_TABLE_MODULES = frozenset({"db/tables.py", "services/audit.py"})
_RAW_AUDIT_SQL = re.compile(
    r"\b(UPDATE\s+audit_events|DELETE\s+FROM\s+audit_events|TRUNCATE\b[^;]*\baudit_events"
    r"|INSERT\s+INTO\s+audit_events)\b",
    re.IGNORECASE,
)


def _mentions_audit_table(node: ast.AST) -> bool:
    return any(
        (isinstance(n, ast.Attribute) and n.attr == "audit_events")
        or (isinstance(n, ast.Name) and n.id == "audit_events")
        for n in ast.walk(node)
    )


def _callee(node: ast.Call) -> str:
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def audit_table_writers(root: Path) -> list[str]:
    """Code that could write the audit log other than `services.audit.record`: any mention of the
    table outside its definition and its writer, any UPDATE / DELETE of it anywhere, any raw SQL
    that writes it."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        module = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if module not in AUDIT_TABLE_MODULES and (
                (isinstance(node, ast.Attribute) and node.attr == "audit_events")
                or (isinstance(node, ast.Name) and node.id == "audit_events")
                or (isinstance(node, ast.alias) and node.name == "audit_events")
            ):
                found.append(f"{module}: uses audit_events")
            if (
                isinstance(node, ast.Call)
                and _callee(node) in {"update", "delete"}
                and any(_mentions_audit_table(arg) for arg in node.args)
            ):
                found.append(f"{module}: {_callee(node)}(audit_events)")
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and _RAW_AUDIT_SQL.search(node.value)
            ):
                found.append(f"{module}: raw SQL on audit_events")
    return found


def test_audit_writer_finder_flags_synthetic_writers(tmp_path: Path) -> None:
    """The guard below, seen red on synthetic modules first."""
    (tmp_path / "db").mkdir()
    (tmp_path / "db" / "tables.py").write_text("audit_events = object()\n")
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "audit.py").write_text(
        "from app.db import tables\n"
        "def record(db): return insert(tables.audit_events)\n"
        "def erase(db): return delete(tables.audit_events)\n"
    )
    (tmp_path / "routes.py").write_text(
        "from app.db.tables import audit_events\n"
        "SQL = 'UPDATE audit_events SET outcome = 1'\n"
        "def fix(db): return update(audit_events)\n"
    )

    assert sorted(audit_table_writers(tmp_path)) == sorted(
        [
            "services/audit.py: delete(audit_events)",
            "routes.py: uses audit_events",
            "routes.py: uses audit_events",
            "routes.py: raw SQL on audit_events",
            "routes.py: update(audit_events)",
        ]
    )


def test_no_route_mutates_audit() -> None:
    """AC-50: the audit log is only read through the API (GET), and the application's only
    writer of the table is `services.audit.record` (an INSERT)."""
    audit_routes = [r for r in api_routes() if r.path.startswith("/api/organization/audit")]
    assert {(r.name, frozenset(r.methods)) for r in audit_routes} == {
        ("list_audit_events", frozenset({"GET"}))
    }
    assert audit_table_writers(APP_DIR) == []


def test_tool_server_admin_routes_declare_expected_permissions() -> None:
    # Spec 056: each person, with their own account.
    of_everyone = {
        ("GET", "/api/tool-servers"): {"agents:use"},
        ("POST", "/api/tool-servers/{server_id}/authorizations"): {
            "agents:use",
            "tools:manage_own",
        },
        ("DELETE", "/api/tool-servers/{server_id}/connection"): {"agents:use"},
        ("GET", "/api/tool-servers/authorize"): {"tools:manage_own"},
        ("GET", "/api/tool-servers/callback"): {"tools:manage_own"},
    }
    expected = of_everyone.keys() | {
        ("GET", "/api/tool-servers/registry"),
        ("POST", "/api/tool-servers/registry/update"),
        ("POST", "/api/tool-servers/discovery"),
        ("GET", "/api/tool-servers/manage"),
        ("POST", "/api/tool-servers"),
        ("PATCH", "/api/tool-servers/{server_id}"),
        ("DELETE", "/api/tool-servers/{server_id}"),
        ("PUT", "/api/tool-servers/{server_id}/secret"),
        ("DELETE", "/api/tool-servers/{server_id}/secret"),
        ("POST", "/api/tool-servers/{server_id}/refresh"),
        ("PUT", "/api/tool-servers/{server_id}/tools/{tool_name}"),
    }
    found = set()
    for route in iter_route_contexts(real_app().routes):
        if route.path.startswith("/api/tool-servers"):
            for method in route.methods:
                found.add((method, route.path))
                needed = of_everyone.get((method, route.path), {"tool_servers:manage"})
                assert declared_permissions(route.dependant) == needed
    assert found == expected


def test_tool_confirmation_route_permission() -> None:
    routes = {route.name: route for route in iter_route_contexts(real_app().routes)}
    route = routes["decide_tool_confirmation"]
    assert (set(route.methods), route.path) == (
        {"POST"},
        "/api/tool-confirmations/{confirmation_id}",
    )
    assert declared_permissions(route.dependant) == {"agents:use"}


def test_history_routes_declare_personal_permission() -> None:
    routes = {route.name: route for route in iter_route_contexts(real_app().routes)}
    for name in (
        "list_conversations",
        "rename_conversation",
        "delete_conversation",
        "delete_conversations",
        "read_conversation",
        "read_older_exchanges",
    ):
        assert declared_permissions(routes[name].dependant) == {"conversations:manage_own"}
