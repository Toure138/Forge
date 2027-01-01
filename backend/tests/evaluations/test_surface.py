"""The evaluation stays out of the platform (spec 005, FR-47, AC-45, surface part; ADR-0006).

No file of the platform (`app/`, `migrations/`, `../frontend/src/`) imports or names
`tests.evaluations` (nor `tests.missions`, spec 032); the routes of `create_app` and the tables of
`tables.metadata` are exactly those of the end of spec 004 (lists frozen below), plus those that
spec 006 adds to the platform (listed apart: the platform changes, not the evaluation tool; plan of
006, RP3); no direct dependency on an observability or evaluation tool is declared by
`pyproject.toml` nor `../frontend/package.json`. The review check of AC-45 (`git diff --stat` since
the end of 004) completes this test (T051).
"""

import json
import re
import tomllib
from collections.abc import Iterable
from pathlib import Path

from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from sqlalchemy import MetaData

from app.db import tables
from tests.route_requests import inventory_app

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent
PLATFORM_DIRS = (
    BACKEND_DIR / "app",
    BACKEND_DIR / "migrations",
    REPO_ROOT / "frontend" / "src",
)
PLATFORM_SUFFIXES = frozenset(
    {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".json", ".css", ".html", ".md", ".ini", ".mako"}
)
PYPROJECT = BACKEND_DIR / "pyproject.toml"
PACKAGE_JSON = REPO_ROOT / "frontend" / "package.json"

# A reference to the evaluation package: dotted or path form, or `from tests import evaluations`.
EVALUATION_REFERENCE = re.compile(
    r"tests[./\\](?:evaluations|missions)\b"
    r"|from\s+tests\s+import\s+(?:\(\s*)?(?:[\w\s,]*,\s*)?(?:evaluations|missions)\b"
)

# Routes of the platform at the end of spec 004 (method, path): frozen, never extended by 005.
ROUTES_AT_END_OF_004 = frozenset(
    {
        ("GET", "/api/agents"),
        ("POST", "/api/agents/{name}/invoke"),
        ("GET", "/api/agents/{name}/models"),
        ("POST", "/api/agents/{name}/stream"),
        ("GET", "/api/auth/callback"),
        ("GET", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
        ("GET", "/api/auth/session"),
        ("GET", "/api/conversations/{conversation_id}/messages/{message_id}/citations/{n}"),
        ("GET", "/api/health"),
        ("GET", "/api/invitations/mine"),
        ("POST", "/api/invitations/{invitation_id}/accept"),
        ("POST", "/api/invitations/{invitation_id}/decline"),
        ("GET", "/api/knowledge-bases"),
        ("POST", "/api/knowledge-bases"),
        ("GET", "/api/knowledge-bases/administration"),
        ("POST", "/api/knowledge-bases/search"),
        ("DELETE", "/api/knowledge-bases/{kb_id}"),
        ("GET", "/api/knowledge-bases/{kb_id}"),
        ("PATCH", "/api/knowledge-bases/{kb_id}"),
        ("GET", "/api/knowledge-bases/{kb_id}/documents"),
        ("POST", "/api/knowledge-bases/{kb_id}/documents"),
        ("DELETE", "/api/knowledge-bases/{kb_id}/documents/{document_id}"),
        ("GET", "/api/knowledge-bases/{kb_id}/documents/{document_id}/original"),
        ("PUT", "/api/knowledge-bases/{kb_id}/level"),
        ("GET", "/api/knowledge-bases/{kb_id}/members"),
        ("POST", "/api/knowledge-bases/{kb_id}/members"),
        ("DELETE", "/api/knowledge-bases/{kb_id}/members/{user_id}"),
        ("PUT", "/api/knowledge-bases/{kb_id}/members/{user_id}"),
        ("GET", "/api/organization"),
        ("PATCH", "/api/organization"),
        ("GET", "/api/organization/audit"),
        ("GET", "/api/organization/invitations"),
        ("POST", "/api/organization/invitations"),
        ("DELETE", "/api/organization/invitations/{invitation_id}"),
        ("POST", "/api/organization/leave"),
        ("GET", "/api/organization/members"),
        ("DELETE", "/api/organization/members/{user_id}"),
        ("PATCH", "/api/organization/members/{user_id}"),
        ("GET", "/api/organization/models"),
        ("PUT", "/api/organization/models"),
        ("GET", "/api/organizations"),
        ("POST", "/api/organizations"),
    }
)

# Tables of the platform at the end of spec 004: no table of results is added by 005.
TABLES_AT_END_OF_004 = frozenset(
    {
        "audit_events",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoints",
        "chunks",
        "conversation_knowledge_bases",
        "conversation_messages",
        "conversations",
        "documents",
        "ingestion_jobs",
        "invitations",
        "knowledge_base_members",
        "knowledge_bases",
        "login_requests",
        "memberships",
        "organizations",
        "sessions",
        "users",
    }
)

# Spec 006 (connecteur Drive): what the platform adds after the end of 004, listed apart so that
# the frozen lists above keep saying what 005 found (RP3 of the tasks of 006). Each task of 006
# that adds a route or a table extends these sets; the evaluation adds none.
ROUTES_ADDED_BY_006: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/drive/authorizations"),
        ("GET", "/api/drive/authorize"),
        ("GET", "/api/drive/callback"),
        ("DELETE", "/api/drive/connection"),
        ("GET", "/api/drive/connection"),
        ("GET", "/api/drive/folders"),
        ("GET", "/api/knowledge-bases/{kb_id}/drive-mounts"),
        ("POST", "/api/knowledge-bases/{kb_id}/drive-mounts"),
        ("DELETE", "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}"),
        ("POST", "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/sync"),
        ("POST", "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/takeover"),
        ("GET", "/api/knowledge-bases/{kb_id}/drive-mounts/{mount_id}/files"),
        ("GET", "/api/knowledge-bases/{kb_id}/documents/{document_id}/drive-link"),
    }
)
TABLES_ADDED_BY_006 = frozenset(
    {
        "drive_access_checks",
        "drive_authorization_requests",
        "drive_connections",
        "drive_items",
        "drive_mounts",
    }
)

# Spec 007 (recherche hybride): the state of the backfill of the search terms (migration 0008).
# The platform changes, not the evaluation tool; no route is added.
TABLES_ADDED_BY_007 = frozenset({"search_backfill"})

# Spec 009 (agents configurés, migration 0010): the evaluation uses none of them (decision Q11).
TABLES_ADDED_BY_009 = frozenset(
    {"configured_agent_knowledge_bases", "configured_agent_shares", "configured_agents"}
)
ROUTES_ADDED_BY_009: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/configured-agents"),
        ("POST", "/api/configured-agents"),
        ("GET", "/api/configured-agents/{agent_id}"),
        ("PATCH", "/api/configured-agents/{agent_id}"),
        ("GET", "/api/configured-agents/administration"),
        ("DELETE", "/api/configured-agents/{agent_id}"),
        ("PUT", "/api/configured-agents/{agent_id}/owner"),
        ("POST", "/api/configured-agents/{agent_id}/shares"),
        ("DELETE", "/api/configured-agents/{agent_id}/shares/{user_id}"),
        ("GET", "/api/configured-agents/{agent_id}/models"),
        ("POST", "/api/configured-agents/{agent_id}/stream"),
    }
)

# Spec 012 (agent Analyste, migration 0011): the evaluation uses none of them.
TABLES_ADDED_BY_012 = frozenset({"analyses", "analysis_documents"})
ROUTES_ADDED_BY_012: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/analyses/{analysis_id}/approve"),
        ("POST", "/api/analyses/{analysis_id}/refuse"),
        ("POST", "/api/analyses/{analysis_id}/stop"),
    }
)

# Spec 013 (quotas, migration 0012): the limits also apply to a campaign, which raises them.
TABLES_ADDED_BY_013 = frozenset({"person_spending", "platform_spending", "spending_reservations"})
ROUTES_ADDED_BY_013: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/organization/spending/me"),
        ("GET", "/api/organization/spending"),
        ("PUT", "/api/organization/spending/limits"),
        ("PUT", "/api/organization/members/{user_id}/spending-limit"),
    }
)

# Spec 018 (premiers workflows, migration 0013): the evaluation uses none of them. Each task that
# adds a route extends the second set.
TABLES_ADDED_BY_018 = frozenset({"workflow_knowledge_bases", "workflow_runs", "workflows"})
# Spec 020 (partage, migration 0017).
TABLES_ADDED_BY_020 = frozenset({"workflow_shares"})
# Spec 022 (envoi vers Google, migration 0018): the evaluation uses none of them.
TABLES_ADDED_BY_022 = frozenset({"drive_export_connections", "result_exports"})
# Spec 023 (lecture des courriels, migration 0019): the evaluation uses none of them.
TABLES_ADDED_BY_023 = frozenset({"gmail_connections"})
# Spec 029 (lecture de l'agenda, migration 0036): the evaluation uses none of them.
TABLES_ADDED_BY_029 = frozenset({"calendar_connections"})
# Spec 041 (envoyer un courriel, migration 0038): the evaluation uses none of them.
TABLES_ADDED_BY_041 = frozenset({"gmail_send_connections", "email_batches", "email_sendings"})
# Spec 045 (envois selon une règle, migration 0040): the evaluation uses none of them.
TABLES_ADDED_BY_045 = frozenset({"email_rules", "email_rule_contents"})
# Spec 024 (external MCP servers): the evaluation uses none of them.
TABLES_ADDED_BY_024 = frozenset({"tool_servers", "tool_server_tools", "tool_confirmations"})
# Spec 015 (versions, draft and trial of an agent, migration 0024).
TABLES_ADDED_BY_015 = frozenset({"configured_agent_versions", "configured_agent_drafts"})
ROUTES_ADDED_BY_015: frozenset[tuple[str, str]] = frozenset(
    {
        ("PUT", "/api/configured-agents/{agent_id}/draft"),
        ("DELETE", "/api/configured-agents/{agent_id}/draft"),
        ("GET", "/api/configured-agents/{agent_id}/draft/models"),
        ("POST", "/api/configured-agents/{agent_id}/draft/stream"),
        ("DELETE", "/api/configured-agents/{agent_id}/draft/trial"),
        ("POST", "/api/configured-agents/{agent_id}/publish"),
        ("POST", "/api/configured-agents/{agent_id}/duplicate"),
        ("GET", "/api/configured-agents/{agent_id}/versions"),
        ("GET", "/api/configured-agents/{agent_id}/versions/{number}"),
        ("DELETE", "/api/configured-agents/{agent_id}/versions/{number}"),
        ("POST", "/api/configured-agents/{agent_id}/versions/{number}/restore"),
    }
)
TABLES_ADDED_BY_028 = frozenset({"document_previews"})
ROUTES_ADDED_BY_018: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/workflows"),
        ("POST", "/api/workflows"),
        ("GET", "/api/workflows/{workflow_id}"),
        ("PUT", "/api/workflows/{workflow_id}"),
        ("DELETE", "/api/workflows/{workflow_id}"),
        ("GET", "/api/workflows/{workflow_id}/launch"),
        ("POST", "/api/workflows/{workflow_id}/runs"),
        ("POST", "/api/workflow-runs/{run_id}/stop"),
        ("POST", "/api/workflow-runs/{run_id}/approve"),
        ("POST", "/api/workflow-runs/{run_id}/refuse"),
        ("GET", "/api/workflow-runs/{run_id}"),
        ("GET", "/api/workflow-runs/{run_id}/sources/{n}"),
        ("GET", "/api/workflow-runs/{run_id}/email-sources/{n}"),
        ("GET", "/api/workflow-runs/{run_id}/event-sources/{n}"),
    }
)

ROUTES_ADDED_BY_020: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/workflows/administration"),
        ("GET", "/api/workflows/{workflow_id}/models"),
        ("PUT", "/api/workflows/{workflow_id}/sharing"),
        ("PUT", "/api/workflows/{workflow_id}/owner"),
        ("POST", "/api/workflows/{workflow_id}/shares"),
        ("DELETE", "/api/workflows/{workflow_id}/shares/{user_id}"),
    }
)

# Spec 021 (proposition de workflow, no table): the evaluation uses none of them.
ROUTES_ADDED_BY_021: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/workflow-proposals/options"),
        ("POST", "/api/workflow-proposals"),
    }
)
# Spec 022 (envoi vers Google): completed by each task that adds a route.
ROUTES_ADDED_BY_022: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/drive/export-connection"),
        ("DELETE", "/api/drive/export-connection"),
        ("POST", "/api/drive/export-authorizations"),
        ("GET", "/api/drive/export-authorize"),
        ("GET", "/api/workflow-runs/{run_id}/exports/check"),
        ("POST", "/api/workflow-runs/{run_id}/exports"),
        ("PUT", "/api/organization/result-export"),
    }
)

# Spec 023: the personal mail authorization.
ROUTES_ADDED_BY_023: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/drive/mail-connection"),
        ("DELETE", "/api/drive/mail-connection"),
        ("POST", "/api/drive/mail-authorizations"),
        ("GET", "/api/drive/mail-authorize"),
        ("PUT", "/api/organization/mail-access"),
        # Spec 029.
        ("GET", "/api/drive/calendar-connection"),
        ("DELETE", "/api/drive/calendar-connection"),
        ("POST", "/api/drive/calendar-authorizations"),
        ("GET", "/api/drive/calendar-authorize"),
        ("PUT", "/api/organization/calendar-access"),
    }
)

# Spec 024: MCP administration, used by no evaluation.
ROUTES_ADDED_BY_024: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/tool-servers/manage"),
        ("POST", "/api/tool-confirmations/{confirmation_id}"),
        ("GET", "/api/tool-servers"),
        ("POST", "/api/tool-servers"),
        ("PATCH", "/api/tool-servers/{server_id}"),
        ("DELETE", "/api/tool-servers/{server_id}"),
        ("PUT", "/api/tool-servers/{server_id}/secret"),
        ("DELETE", "/api/tool-servers/{server_id}/secret"),
        ("POST", "/api/tool-servers/{server_id}/refresh"),
        ("PUT", "/api/tool-servers/{server_id}/tools/{tool_name}"),
    }
)

ROUTES_ADDED_BY_014 = frozenset(
    {
        ("GET", "/api/conversations/{conversation_id}"),
        ("GET", "/api/conversations/{conversation_id}/exchanges"),
        ("POST", "/api/conversations/list"),
        ("PUT", "/api/conversations/{conversation_id}/title"),
        ("DELETE", "/api/conversations/{conversation_id}"),
        ("DELETE", "/api/conversations"),
    }
)

# Spec 017: the private files of a conversation, never read by an evaluation (FR-15).
ROUTES_ADDED_BY_017 = frozenset(
    {
        ("POST", "/api/conversations/{conversation_id}/attachments"),
        ("POST", "/api/agents/rag/attachments"),
        ("POST", "/api/configured-agents/{agent_id}/attachments"),
        ("GET", "/api/conversations/{conversation_id}/attachments"),
        ("GET", "/api/conversations/{conversation_id}/attachments/{attachment_id}/original"),
        ("DELETE", "/api/conversations/{conversation_id}/attachments/{attachment_id}"),
    }
)

# Spec 028: the previews made by Forge, never seen by a model nor by an evaluation (FR-17).
ROUTES_ADDED_BY_028 = frozenset({("GET", "/api/previews/{preview_id}")})

# Spec 042 (the browser copilot, migration 0025) and spec 030 (deleting an organization, 0026).
TABLES_ADDED_BY_042 = frozenset({"copilot_links", "copilot_forbidden_sites"})
# Spec 043 (the copilot acts on the page, migration 0039): the evaluation uses none of them.
TABLES_ADDED_BY_043 = frozenset({"copilot_action_sites"})
ROUTES_ADDED_BY_043: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/organization/copilot/actions"),
        ("PUT", "/api/organization/copilot/actions"),
        ("POST", "/api/copilot/actions"),
        ("POST", "/api/copilot/actions/done"),
    }
)
ROUTES_ADDED_BY_042: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/copilot/links"),
        ("POST", "/api/copilot/links"),
        ("DELETE", "/api/copilot/links/{link_id}"),
        ("POST", "/api/copilot/claim"),
        ("DELETE", "/api/copilot/link"),
        ("GET", "/api/copilot/organizations"),
        ("GET", "/api/copilot/setup"),
        ("POST", "/api/copilot/models"),
        ("POST", "/api/copilot/ask"),
        ("POST", "/api/copilot/citation"),
        ("PUT", "/api/organization/copilot"),
        ("GET", "/api/organization/copilot/sites"),
        ("PUT", "/api/organization/copilot/sites"),
    }
)
TABLES_ADDED_BY_030 = frozenset({"erased_organizations"})
# Spec 031 (the support access, migration 0027).
TABLES_ADDED_BY_031 = frozenset({"support_codes", "support_requests"})
# Spec 033 (the Missions, migration 0028).
TABLES_ADDED_BY_033 = frozenset({"missions"})
# Spec 049 (an assistant made in a conversation, migration 0043).
TABLES_ADDED_BY_049 = frozenset({"agent_guides"})
TABLES_ADDED_BY_063 = frozenset({"regular_tasks"})
TABLES_ADDED_BY_050 = frozenset({"agent_favorites"})
TABLES_ADDED_BY_052 = frozenset({"data_sources", "data_source_people", "data_source_tables"})
TABLES_ADDED_BY_054 = frozenset({"registry_servers", "registry_state"})
TABLES_ADDED_BY_056 = frozenset(
    {"tool_server_logins", "tool_server_connections", "tool_server_authorizations"}
)
ROUTES_ADDED_BY_030: frozenset[tuple[str, str]] = frozenset(
    (method, "/api/organization/deletion") for method in ("GET", "POST", "DELETE")
)
ROUTES_ADDED_BY_031: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/organization/support"),
        ("GET", "/api/organization/support/requests"),
        ("PUT", "/api/organization/support/code"),
        ("POST", "/api/organization/support/requests/{request_id}/accept"),
        ("POST", "/api/organization/support/requests/{request_id}/refuse"),
        ("POST", "/api/organization/support/requests/{request_id}/stop"),
        ("GET", "/api/support/requests"),
        ("POST", "/api/support/requests"),
        ("GET", "/api/support/requests/{request_id}/sheet/{part}"),
    }
)
ROUTES_ADDED_BY_033: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/missions/preparation-costs"),
        ("GET", "/api/missions/{mission_id}"),
        ("POST", "/api/missions/{mission_id}/approve"),
        ("POST", "/api/missions/{mission_id}/refuse"),
        ("POST", "/api/missions/{mission_id}/stop"),
    }
)
ROUTES_ADDED_BY_035: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/missions/{mission_id}/calculations/{n}"),
        ("GET", "/api/missions/{mission_id}/calculations/{n}/rows/{row}"),
        ("GET", "/api/missions/{mission_id}/workbook"),
    }
)
# Spec 036 (plan P8): a result as a Word or PowerPoint file, and the setting of the organization.
ROUTES_ADDED_BY_036: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/conversations/{conversation_id}/messages/{message_id}/file"),
        ("POST", "/api/conversations/{conversation_id}/messages/{message_id}/file"),
        ("GET", "/api/workflow-runs/{run_id}/file"),
        ("POST", "/api/workflow-runs/{run_id}/file"),
        ("PUT", "/api/organization/result-files"),
    }
)
# Spec 037 (plan P7): the web, for the whole organization.
ROUTES_ADDED_BY_037: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/organization/web"),
        ("PUT", "/api/organization/web"),
        ("POST", "/api/missions/{mission_id}/sending"),
    }
)

ROUTES_ADDED_BY_038: frozenset[tuple[str, str]] = frozenset(
    {("POST", "/api/choices"), ("GET", "/api/organization/usage")}
)

ROUTES_ADDED_BY_039: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/methods/draft"),
        ("POST", "/api/methods/variables"),
        ("POST", "/api/methods"),
        ("GET", "/api/methods/{workflow_id}"),
        ("PUT", "/api/methods/{workflow_id}"),
        ("GET", "/api/methods/{workflow_id}/launch"),
        ("POST", "/api/methods/{workflow_id}/launch"),
    }
)

# Spec 044 (plan P11, P12): an email or an event read again, a result of a Mission sent to Google.
ROUTES_ADDED_BY_044: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/missions/{mission_id}/sources/{n}"),
        ("GET", "/api/conversations/{conversation_id}/messages/{message_id}/exports/check"),
        ("POST", "/api/conversations/{conversation_id}/messages/{message_id}/exports"),
    }
)

# Spec 041 (plan, « Contrat »): the authorization to send an email, what an organization allows, and
# the emails that a Mission prepared.
ROUTES_ADDED_BY_041: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/drive/mail-sending-connection"),
        ("DELETE", "/api/drive/mail-sending-connection"),
        ("POST", "/api/drive/mail-sending-authorizations"),
        ("GET", "/api/drive/mail-sending-authorize"),
        ("GET", "/api/organization/mail-sending"),
        ("PUT", "/api/organization/mail-sending"),
        ("GET", "/api/missions/{mission_id}/emails"),
        ("PUT", "/api/missions/{mission_id}/emails/messages/{n}"),
        ("DELETE", "/api/missions/{mission_id}/emails/messages/{n}"),
        ("POST", "/api/missions/{mission_id}/emails/send"),
        ("POST", "/api/missions/{mission_id}/emails/next"),
        ("POST", "/api/missions/{mission_id}/emails/stop"),
    }
)
# Spec 045 (plan, « Contrat »): the rules by which emails leave without a click.
ROUTES_ADDED_BY_045: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/email-rules"),
        ("GET", "/api/email-rules/draft"),
        ("POST", "/api/email-rules/trial"),
        ("POST", "/api/email-rules"),
        ("POST", "/api/email-rules/stop-all"),
        ("DELETE", "/api/email-rules/{rule_id}"),
        ("GET", "/api/organization/mail-rules"),
        ("PUT", "/api/organization/mail-rules"),
        ("POST", "/api/organization/mail-rules/stop-all"),
    }
)

ROUTES_ADDED_BY_047: frozenset[tuple[str, str]] = frozenset(
    {("POST", "/api/knowledge-bases/{kb_id}/documents/from-attachment")}
)

_CALCULATION = "/api/conversations/{conversation_id}/messages/{message_id}/calculations/{n}"
ROUTES_ADDED_BY_048: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", _CALCULATION),
        ("GET", _CALCULATION + "/rows/{row}"),
        ("GET", _CALCULATION + "/left-out"),
        ("GET", "/api/missions/{mission_id}/calculations/{n}/left-out"),
        ("GET", "/api/photo-readings/offer"),
        ("POST", "/api/photo-readings"),
    }
)

_GUIDE = "/api/agent-guide"
ROUTES_ADDED_BY_049: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", _GUIDE),
        ("POST", _GUIDE),
        ("DELETE", _GUIDE),
        ("POST", _GUIDE + "/answers"),
        ("POST", _GUIDE + "/back"),
        ("PUT", _GUIDE + "/draft"),
        ("POST", _GUIDE + "/agent"),
    }
)
ROUTES_ADDED_BY_050: frozenset[tuple[str, str]] = frozenset(
    (method, "/api/configured-agents/{agent_id}/favorite") for method in ("PUT", "DELETE")
)
# Spec 051: the applications and the public data, without a table nor a package of their own.
ROUTES_ADDED_BY_051: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/applications"),
        ("GET", "/api/public-data/status"),
        ("POST", "/api/public-data/search"),
        ("GET", "/api/public-data/datasets/{dataset_id}"),
        ("GET", "/api/public-data/files/{file_id}/preview"),
        ("POST", "/api/conversations/{conversation_id}/attachments/public"),
        ("POST", "/api/agents/rag/attachments/public"),
        ("POST", "/api/configured-agents/{agent_id}/attachments/public"),
        ("GET", "/api/organization/public-data"),
        ("PUT", "/api/organization/public-data"),
    }
)
# Spec 052: the databases of the organization.
_DATA = "/api/data-sources"
ROUTES_ADDED_BY_052: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", _DATA),
        ("POST", _DATA),
        ("GET", _DATA + "/manage"),
        ("PATCH", _DATA + "/{source_id}"),
        ("DELETE", _DATA + "/{source_id}"),
        ("PUT", _DATA + "/{source_id}/connection"),
        ("GET", _DATA + "/{source_id}/tables"),
        ("PUT", _DATA + "/{source_id}/tables"),
        ("POST", _DATA + "/{source_id}/preview"),
        ("POST", "/api/conversations/{conversation_id}/attachments/data"),
        ("POST", "/api/agents/rag/attachments/data"),
        ("POST", "/api/configured-agents/{agent_id}/attachments/data"),
    }
)
# Spec 054: the copy of the official MCP registry.
ROUTES_ADDED_BY_054: frozenset[tuple[str, str]] = frozenset(
    {("GET", "/api/tool-servers/registry"), ("POST", "/api/tool-servers/registry/update")}
)
# Spec 056: my own account at the server of a publisher.
ROUTES_ADDED_BY_056: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/tool-servers/authorize"),
        ("GET", "/api/tool-servers/callback"),
        ("POST", "/api/tool-servers/{server_id}/authorizations"),
        ("DELETE", "/api/tool-servers/{server_id}/connection"),
    }
)
# Spec 059: a Mission goes on without its page.
ROUTES_ADDED_BY_059: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/activity"),  # « /missions/mine » before spec 064
        ("GET", "/api/missions/{mission_id}/follow"),
        ("POST", "/api/missions/{mission_id}/seen"),
    }
)
# Spec 062: a tool searched at Hugging Face.
ROUTES_ADDED_BY_062: frozenset[tuple[str, str]] = frozenset(
    {("POST", "/api/tool-servers/discovery")}
)
# Spec 063: a plan done again at regular dates.
ROUTES_ADDED_BY_063: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/regular-tasks"),
        ("GET", "/api/regular-tasks/offer"),
        ("POST", "/api/regular-tasks"),
        ("PATCH", "/api/regular-tasks/{task_id}"),
        ("DELETE", "/api/regular-tasks/{task_id}"),
    }
)
# Spec 053: a file of one's own Drive, and a source read again.
ROUTES_ADDED_BY_053: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/drive/files"),
        ("POST", "/api/conversations/{conversation_id}/attachments/drive"),
        ("POST", "/api/agents/rag/attachments/drive"),
        ("POST", "/api/configured-agents/{agent_id}/attachments/drive"),
        ("POST", "/api/conversations/{conversation_id}/attachments/{attachment_id}/refresh"),
    }
)

# Observability and evaluation tools (spec 005, FR-47, FR-48; constitution VII). `arizeai` is
# the npm scope of Arize Phoenix. A transitive dependency (`langsmith` through `langchain`) is
# not a direct one and is allowed.
OBSERVABILITY_PACKAGES = frozenset({"langsmith", "langfuse", "arize-phoenix", "arizeai", "ragas"})


def platform_references(roots: Iterable[Path]) -> list[str]:
    """`path:line` of every platform file that imports or names `tests.evaluations`."""
    found: list[str] = []
    for root in roots:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix not in PLATFORM_SUFFIXES:
                continue
            if "node_modules" in path.parts or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for number, line in enumerate(text.splitlines(), start=1):
                if EVALUATION_REFERENCE.search(line):
                    found.append(f"{path.relative_to(REPO_ROOT).as_posix()}:{number}")
    return found


def route_inventory(app: FastAPI) -> set[tuple[str, str]]:
    """(method, path) of every effective route; a route without methods (a mount) by its type."""
    inventory: set[tuple[str, str]] = set()
    for route in iter_route_contexts(app.routes):
        methods: Iterable[str] = getattr(route, "methods", None) or {type(route).__name__}
        path = route.path or ""
        inventory.update((method, path) for method in methods)
    return inventory


def table_names(metadata: MetaData) -> set[str]:
    return set(metadata.tables)


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _is_observability_package(name: str) -> bool:
    """`langsmith`, `langfuse-langchain`, `arize_phoenix`, `@langfuse/core`, `@arizeai/x`, …"""
    parts = [_normalize(part) for part in name.lstrip("@").split("/")]
    return any(
        part == forbidden or part.startswith(f"{forbidden}-")
        for part in parts
        for forbidden in OBSERVABILITY_PACKAGES
    )


def _requirement_name(requirement: str) -> str:
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    assert match is not None, f"unreadable requirement in pyproject.toml: {requirement!r}"
    return match.group(1)


def observability_dependencies(pyproject: Path, package_json: Path) -> list[str]:
    """Direct dependencies of the backend (project and groups) and of the frontend (all kinds)
    that are observability or evaluation tools."""
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    requirements = list(project.get("project", {}).get("dependencies", []))
    for extra in project.get("project", {}).get("optional-dependencies", {}).values():
        requirements.extend(extra)
    for group in project.get("dependency-groups", {}).values():
        requirements.extend(item for item in group if isinstance(item, str))
    names = [f"pyproject.toml: {_requirement_name(item)}" for item in requirements]
    package = json.loads(package_json.read_text(encoding="utf-8"))
    for kind in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        names.extend(f"package.json: {name}" for name in package.get(kind, {}))
    return [name for name in names if _is_observability_package(name.split(": ", 1)[1])]


ROUTES_ADDED_BY_040: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/forge"),
        ("POST", "/api/forge/actions"),
        ("POST", "/api/forge/answers"),
        ("POST", "/api/copilot/choice"),
    }
)


def test_evaluation_stays_out_of_the_platform() -> None:
    references = platform_references(PLATFORM_DIRS)
    assert not references, (
        f"the platform imports or names tests.evaluations: {references} "
        "(the evaluation is a tool outside the platform, FR-47, ADR-0006)"
    )

    routes = route_inventory(inventory_app())
    expected_routes = (
        ROUTES_AT_END_OF_004
        | ROUTES_ADDED_BY_006
        | ROUTES_ADDED_BY_009
        | ROUTES_ADDED_BY_012
        | ROUTES_ADDED_BY_013
        | ROUTES_ADDED_BY_018
        | ROUTES_ADDED_BY_020
        | ROUTES_ADDED_BY_021
        | ROUTES_ADDED_BY_022
        | ROUTES_ADDED_BY_023
        | ROUTES_ADDED_BY_024
        | ROUTES_ADDED_BY_014
        | ROUTES_ADDED_BY_017
        | ROUTES_ADDED_BY_028
        | ROUTES_ADDED_BY_015
        | ROUTES_ADDED_BY_042
        | ROUTES_ADDED_BY_030
        | ROUTES_ADDED_BY_031
        | ROUTES_ADDED_BY_033
        | ROUTES_ADDED_BY_035
        | ROUTES_ADDED_BY_036
        | ROUTES_ADDED_BY_037
        | ROUTES_ADDED_BY_038
        | ROUTES_ADDED_BY_039
        | ROUTES_ADDED_BY_044
        | ROUTES_ADDED_BY_041
        | ROUTES_ADDED_BY_045
        | ROUTES_ADDED_BY_047
        | ROUTES_ADDED_BY_048
        | ROUTES_ADDED_BY_049
        | ROUTES_ADDED_BY_050
        | ROUTES_ADDED_BY_063
        | ROUTES_ADDED_BY_051
        | ROUTES_ADDED_BY_052
        | ROUTES_ADDED_BY_053
        | ROUTES_ADDED_BY_054
        | ROUTES_ADDED_BY_056
        | ROUTES_ADDED_BY_059
        | ROUTES_ADDED_BY_062
        | ROUTES_ADDED_BY_043
        | ROUTES_ADDED_BY_040
    )
    assert routes == expected_routes, (
        "the routes differ from those of the end of spec 004, 006, 009, 012, 013, 018, 020, 021 "
        "and 022 (FR-47, AC-45): "
        f"added {sorted(routes - expected_routes)}, "
        f"removed {sorted(expected_routes - routes)}"
    )

    names = table_names(tables.metadata)
    expected_tables = (
        TABLES_AT_END_OF_004
        | TABLES_ADDED_BY_006
        | TABLES_ADDED_BY_049
        | TABLES_ADDED_BY_050
        | TABLES_ADDED_BY_052
        | TABLES_ADDED_BY_054
        | TABLES_ADDED_BY_056
        | TABLES_ADDED_BY_063
        | TABLES_ADDED_BY_007
        | TABLES_ADDED_BY_009
        | TABLES_ADDED_BY_012
        | TABLES_ADDED_BY_013
        | TABLES_ADDED_BY_018
        | TABLES_ADDED_BY_020
        | TABLES_ADDED_BY_022
        | TABLES_ADDED_BY_023
        | TABLES_ADDED_BY_029
        | TABLES_ADDED_BY_041
        | TABLES_ADDED_BY_045
        | TABLES_ADDED_BY_024
        | TABLES_ADDED_BY_028
        | TABLES_ADDED_BY_015
        | TABLES_ADDED_BY_042
        | TABLES_ADDED_BY_043
        | TABLES_ADDED_BY_030
        | TABLES_ADDED_BY_031
        | TABLES_ADDED_BY_033
    )
    assert names == expected_tables, (
        "the tables differ from those of the end of spec 004 and of specs 006, 007, 009, 012, "
        "013, 018, 020, 022, 023, 024 and 028 (FR-47, AC-45): "
        f"added {sorted(names - expected_tables)}, "
        f"removed {sorted(expected_tables - names)}"
    )

    tools = observability_dependencies(PYPROJECT, PACKAGE_JSON)
    assert not tools, (
        f"direct dependency on an observability or evaluation tool: {tools} "
        "(none in spec 005, FR-47, FR-48)"
    )
