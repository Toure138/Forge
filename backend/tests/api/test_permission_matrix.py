"""AC-27 (FR-23), spec 003 AC-12 (FR-13), spec 004 AC-6 (FR-65), spec 006 AC-56 (FR-55), spec 009
(FR-1), spec 013 (AC-1) and spec 018 (FR-1): every cell of the role matrix, through the API.

The matrix is the specs' tables (spec 001 FR-23, extended by spec 003 FR-13, spec 004 FR-65, spec
006 FR-55, the plans of specs 009 and 013, spec 018 FR-1), copied AS IS below (not computed from
`app/core/authz.py`): each row is tried by one or more API actions, by a user holding each role.
✅ → 2xx, ❌ → 403
`permission_denied`; on a knowledge base the actor is not a member of (spec 004), ❌ is the refusal
of that base (plan « Réponses de refus »): 404 `knowledge_base_not_found` for a Member of the
organization (FR-4), 403 `not_a_knowledge_base_member` for an Owner or an Admin (FR-13), 403
`permission_denied` for a Guest (no `knowledge_bases:use` nor `agents:use`).

The world is rebuilt for each case (empty database, then one organization with the acting user, one
target of each role, one pending invitation of each role, and three knowledge bases owned by the
target Owner: « Mine », where the actor is a reader, « Other » and « Secret », confidential, where
the actor is not a member), so no case depends on another. To keep the suite fast (208 cases),
the cases share ONE application, started once for the module, and each world is written in a single
transaction by `build_case` (local to this file): only the acting user gets a session, and the
browser switches to it.
"""

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.auth.sessions import SESSION_COOKIE, hash_token, new_token
from tests.conftest import client_for, connect_test_database, create_test_app
from tests.db.conftest import DEFAULT_MODEL_ID, insert, org_row, organization_rules, set_context
from tests.factories import CSRF_HEADER, ORG_HEADER
from tests.fakes.clock import FakeClock
from tests.fakes.google import FakeGoogle

# specs/001-organisations-auth-rbac/spec.md, FR-23, copied as is.
FR_23 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Voir ses organisations et son propre rôle, choisir l'organisation active | ✅ | ✅ | ✅ | ✅ |
  | Quitter l'organisation (FR-29) | ✅ (sauf dernier Propriétaire) | ✅ | ✅ | ✅ |
  | Utiliser les agents intégrés (spec 000) | ✅ | ✅ | ✅ | ❌ (FR-31) |
  | Voir les membres et les invitations en attente | ✅ | ✅ | ❌ | ❌ |
  | Inviter, retirer, changer de rôle des Membres et des Invités ; révoquer leurs invitations | ✅ | ✅ | ❌ | ❌ |
  | Nommer ou retirer des Admins | ✅ | ❌ | ❌ | ❌ |
  | Consulter le journal d'audit de l'organisation | ✅ | ✅ | ❌ | ❌ |
  | Nommer ou retirer des Propriétaires (FR-27 bis) | ✅ | ❌ | ❌ | ❌ |
  | Renommer l'organisation (FR-13 bis) | ✅ | ❌ | ❌ | ❌ |
"""  # noqa: E501

# specs/003-passerelle-modeles/spec.md, FR-13, copied as is (rows added to the matrix).
FR_13 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Voir les modèles utilisables dans l'organisation et choisir le modèle d'une conversation | ✅ | ✅ | ✅ | ❌ |
  | Voir le catalogue complet (avec l'état de chaque modèle) et les règles de modèles de l'organisation | ✅ | ✅ | ❌ | ❌ |
  | **Gérer les modèles de l'organisation** : autoriser, retirer, désigner le modèle par défaut | ✅ | ✅ | ❌ | ❌ |
"""  # noqa: E501

# specs/004-bases-de-connaissances/spec.md, FR-65, copied as is (rows added to the matrix).
FR_65 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Créer une base de connaissances, être membre d'une base | ✅ | ✅ | ✅ | ❌ |
  | Utiliser l'agent RAG intégré (sur les bases dont on est membre) | ✅ | ✅ | ✅ | ❌ |
  | Voir toutes les bases (métadonnées, FR-10) et les gérer : supprimer, désigner un Propriétaire de base, s'y ajouter soi-même | ✅ | ✅ | ❌ | ❌ |
  | Changer le niveau de confidentialité de n'importe quelle base, dans les deux sens, même sans en être membre (FR-55) | ✅ | ✅ | ❌ | ❌ |
  | Lire le contenu d'une base dont on n'est pas membre | ❌ | ❌ | ❌ | ❌ |
  | Choisir les modèles permis pour les bases confidentielles | ✅ | ✅ | ❌ | ❌ |
"""  # noqa: E501

# specs/006-connecteur-drive/spec.md, FR-55 (row added to the matrix). The other routes of one's own
# Drive are personal (`require_authenticated`): no role of an organization opens them.
FR_55_DRIVE = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Connecter son Drive | ✅ | ✅ | ✅ | ❌ |
"""

# specs/009-agents-configures/plan.md, « Permissions d'organisation » (rows added to the matrix).
AGENTS_009 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Utiliser les agents partagés nommément | ✅ | ✅ | ✅ | ✅ |
  | Créer un agent, en être propriétaire | ✅ | ✅ | ✅ | ❌ |
  | Vue de gestion, suppression, désignation d'un propriétaire | ✅ | ✅ | ❌ | ❌ |
"""

# specs/013-quotas/plan.md, « Contrat API » (rows added to the matrix).
SPENDING_013 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Voir sa propre dépense et sa limite | ✅ | ✅ | ✅ | ✅ |
  | Voir la dépense de chaque personne, changer les limites | ✅ | ✅ | ❌ | ❌ |
"""

# specs/018-premiers-workflows/spec.md, FR-1 (row added to the matrix).
WORKFLOWS_018 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Créer un workflow, voir et lancer les siens | ✅ | ✅ | ✅ | ❌ |
"""

# specs/020-partage-workflows/spec.md, FR-1, FR-4, FR-14 and FR-15 (rows added to the matrix).
WORKFLOWS_020 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Partager un de ses workflows | ✅ | ✅ | ✅ | ❌ |
  | Voir tous les workflows (métadonnées), en supprimer un, lui désigner un propriétaire | ✅ | ✅ | ❌ | ❌ |
"""  # noqa: E501

# specs/022-envoyer-vers-google/plan.md, P3 and P6 (FR-14, FR-15; rows added to the matrix).
RESULTS_022 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Envoyer le résultat d'une de ses exécutions vers Google | ✅ | ✅ | ✅ | ❌ |
  | Permettre ou couper l'envoi vers Google pour l'organisation | ✅ | ✅ | ❌ | ❌ |
"""

MAIL_023 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Autoriser la lecture de ses courriels | ✅ | ✅ | ✅ | ❌ |
  | Régler la lecture des courriels pour l'organisation | ✅ | ✅ | ❌ | ❌ |
"""

# specs/029-lire-son-agenda/spec.md, FR-14 and FR-15 (rows added to the matrix).
CALENDAR_029 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Autoriser la lecture de son agenda | ✅ | ✅ | ✅ | ❌ |
  | Régler la lecture de l'agenda pour l'organisation | ✅ | ✅ | ❌ | ❌ |
  | Autoriser l'envoi de courriels | ✅ | ✅ | ✅ | ❌ |
  | Régler l'envoi de courriels pour l'organisation | ✅ | ✅ | ❌ | ❌ |
"""

# specs/031-acces-de-support/spec.md, FR-5, FR-7 and FR-8 (rows added to the matrix).
SUPPORT_031 = """
  | Action | Propriétaire | Admin | Membre | Invité |
  |---|:-:|:-:|:-:|:-:|
  | Savoir qu'un accès de support est ouvert | ✅ | ✅ | ❌ | ❌ |
  | Voir et remplacer le code de support, relire les demandes | ✅ | ❌ | ❌ | ❌ |
"""

ROLES = ("owner", "admin", "member", "guest")  # the table's columns, in order
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}
KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
NOT_A_MEMBER = {
    "code": "not_a_knowledge_base_member",
    "message": "You are not a member of this knowledge base.",
}


def parse_matrix(table: str) -> dict[str, dict[str, bool]]:
    """{row label: {role: allowed}}; a cell is allowed when it starts with ✅."""
    rows = [line.strip() for line in table.strip().splitlines()][2:]  # header, separator
    matrix = {}
    for row in rows:
        label, *cells = (cell.strip() for cell in row.strip("|").split("|"))
        assert len(cells) == len(ROLES), row
        assert all(cell[0] in "✅❌" for cell in cells), row
        matrix[label] = {
            role: cell.startswith("✅") for role, cell in zip(ROLES, cells, strict=True)
        }
    return matrix


MATRIX = (
    parse_matrix(FR_23)
    | parse_matrix(FR_13)
    | parse_matrix(FR_65)
    | parse_matrix(FR_55_DRIVE)
    | parse_matrix(AGENTS_009)
    | parse_matrix(SPENDING_013)
    | parse_matrix(WORKFLOWS_018)
    | parse_matrix(WORKFLOWS_020)
    | parse_matrix(RESULTS_022)
    | parse_matrix(MAIL_023)
    | parse_matrix(CALENDAR_029)
    | parse_matrix(SUPPORT_031)
)


@dataclass(frozen=True)
class Case:
    """The world of one case: `actor` holds the role under test in `org`; `targets[role]` is
    another member holding `role`; `invitations[role]` is a pending invitation for `role`;
    `bases[name]` is a knowledge base (spec 004, `build_case`)."""

    org: uuid.UUID
    actor: uuid.UUID
    session_token: str
    csrf_token: str
    targets: dict[str, uuid.UUID]
    invitations: dict[str, uuid.UUID]
    bases: dict[str, uuid.UUID]


Action = Callable[[TestClient, Case], httpx.Response]


def set_role(target: str, role: str) -> Action:
    return lambda c, case: c.patch(
        f"/api/organization/members/{case.targets[target]}", json={"role": role}
    )


def remove(target: str) -> Action:
    return lambda c, case: c.delete(f"/api/organization/members/{case.targets[target]}")


def invite(role: str) -> Action:
    return lambda c, case: c.post(
        "/api/organization/invitations", json={"email": f"new-{role}@acme.example", "role": role}
    )


def revoke(role: str) -> Action:
    return lambda c, case: c.delete(f"/api/organization/invitations/{case.invitations[role]}")


# Spec 004: the actor's address (`_user`) and the address of the target Member.
ACTOR_EMAIL = "actor@acme.example"
TARGET_MEMBER_EMAIL = "target-member@acme.example"


def base_path(base: str, suffix: str = "") -> Action:
    return lambda c, case: c.get(f"/api/knowledge-bases/{case.bases[base]}{suffix}")


def start_rag(base: str) -> Action:
    """A RAG run on `base`; « Mine » has no document: the run ends `no_documents`, without
    calling any model (AC-54), so the shared application needs no scripted reply."""
    return lambda c, case: c.post(
        "/api/agents/rag/invoke",
        json={"message": "Quel est le préavis ?", "knowledge_base_ids": [str(case.bases[base])]},
    )


def search(base: str) -> Action:
    return lambda c, case: c.post(
        "/api/knowledge-bases/search",
        json={"query": "Quel est le préavis ?", "knowledge_base_ids": [str(case.bases[base])]},
    )


def add_to_other(email: str, role: str) -> Action:
    return lambda c, case: c.post(
        f"/api/knowledge-bases/{case.bases['other']}/members", json={"email": email, "role": role}
    )


def create_workflow(c: TestClient, case: Case) -> httpx.Response:
    return c.post(
        "/api/workflows",
        json={
            "name": "Nouveautés",
            "knowledge_base_ids": [str(case.bases["mine"])],
            "steps": [
                {"block": "search", "name": "Chercher", "mode": "recent", "max_documents": 5},
                {"block": "write", "name": "Résumer", "instructions": "Résumez."},
            ],
        },
    )


def request_proposal(c: TestClient, _: Case) -> httpx.Response:
    return c.post(
        "/api/workflow-proposals",
        json={"need": "Résumer.", "model_id": DEFAULT_MODEL_ID, "max_cost_usd": 5},
    )


def my_workflow(c: TestClient, case: Case) -> str:
    """The path of a workflow of the actor; of none, for whoever cannot create one."""
    made = create_workflow(c, case)
    return f"/api/workflows/{made.json()['id'] if made.is_success else uuid.uuid4()}"


def my_finished_run(c: TestClient, case: Case) -> str:
    """The path of a run of the actor over with a result (spec 022), written as its stream
    leaves it; of none, for whoever cannot create a workflow."""
    made = create_workflow(c, case)
    if not made.is_success:
        return f"/api/workflow-runs/{uuid.uuid4()}"
    workflow_id = uuid.UUID(made.json()["id"])
    with connect_test_database("TEST_DATABASE_URL") as conn:
        set_context(conn, org=case.org, user=case.actor)
        (steps,) = conn.execute(
            "SELECT steps FROM workflows WHERE id = %s", (workflow_id,)
        ).fetchone()
        run = org_row(
            "workflow_runs",
            case.org,
            case.actor,
            workflow_id=workflow_id,
            steps=Jsonb(steps),
            blocks=[step["block"] for step in steps],
            knowledge_base_ids=[case.bases["mine"]],
            status="completed",
            step_index=len(steps) - 1,
            answers=None,
            pending=None,
            deadline=None,
        )
        run["finished_at"] = run["created_at"]
        insert(conn, "workflow_runs", run)
        conn.commit()
    return f"/api/workflow-runs/{run['id']}"


def share_workflow(c: TestClient, path: str) -> httpx.Response:
    return c.post(f"{path}/shares", json={"email": TARGET_MEMBER_EMAIL})


def unshare_workflow(c: TestClient, case: Case, path: str) -> httpx.Response:
    share_workflow(c, path)
    return c.delete(f"{path}/shares/{case.targets['member']}")


def set_level(base: str, level: str) -> Action:
    return lambda c, case: c.put(
        f"/api/knowledge-bases/{case.bases[base]}/level", json={"level": level}
    )


# The API actions that try each row of the matrix (labels exactly as in FR_23).
ACTIONS: dict[str, dict[str, Action]] = {
    "Voir ses organisations et son propre rôle, choisir l'organisation active": {
        "list_my_organizations": lambda c, _: c.get("/api/organizations"),
        "get_active_organization": lambda c, _: c.get("/api/organization"),
    },
    "Quitter l'organisation (FR-29)": {
        "leave": lambda c, _: c.post("/api/organization/leave"),
    },
    "Utiliser les agents intégrés (spec 000)": {
        "list_agents": lambda c, _: c.get("/api/agents"),
    },
    "Voir les membres et les invitations en attente": {
        "list_members": lambda c, _: c.get("/api/organization/members"),
        "list_invitations": lambda c, _: c.get("/api/organization/invitations"),
    },
    "Inviter, retirer, changer de rôle des Membres et des Invités ; révoquer leurs invitations": {
        "invite_member": invite("member"),
        "invite_guest": invite("guest"),
        "remove_member": remove("member"),
        "remove_guest": remove("guest"),
        "change_member_to_guest": set_role("member", "guest"),
        "change_guest_to_member": set_role("guest", "member"),
        "revoke_member_invitation": revoke("member"),
        "revoke_guest_invitation": revoke("guest"),
    },
    "Nommer ou retirer des Admins": {
        "invite_admin": invite("admin"),
        "promote_member_to_admin": set_role("member", "admin"),
        "demote_admin_to_member": set_role("admin", "member"),
        "remove_admin": remove("admin"),
    },
    "Consulter le journal d'audit de l'organisation": {
        "read_audit": lambda c, _: c.get("/api/organization/audit"),
    },
    "Nommer ou retirer des Propriétaires (FR-27 bis)": {
        "invite_owner": invite("owner"),
        "promote_member_to_owner": set_role("member", "owner"),
        "demote_owner_to_admin": set_role("owner", "admin"),
        "remove_owner": remove("owner"),
    },
    "Renommer l'organisation (FR-13 bis)": {
        "rename": lambda c, _: c.patch("/api/organization", json={"name": "Acme Renamed"}),
    },
    # spec 003, FR-13
    "Voir les modèles utilisables dans l'organisation et choisir le modèle d'une conversation": {
        "list_usable_models": lambda c, _: c.get("/api/agents/assistant/models"),
    },
    "Voir le catalogue complet (avec l'état de chaque modèle) et les règles de modèles de "
    "l'organisation": {
        "read_model_rules": lambda c, _: c.get("/api/organization/models"),
    },
    "**Gérer les modèles de l'organisation** : autoriser, retirer, désigner le modèle par défaut": {
        # The current rules sent back: 200 without any write, no preparation needed.
        "update_model_rules": lambda c, _: c.put(
            "/api/organization/models",
            json={
                "allowed_model_ids": [DEFAULT_MODEL_ID],
                "default_model_id": DEFAULT_MODEL_ID,
                "confidential_model_ids": [],
            },
        ),
    },
    # spec 004, FR-65
    "Créer une base de connaissances, être membre d'une base": {
        "create_knowledge_base": lambda c, _: c.post(
            "/api/knowledge-bases", json={"name": "Juridique", "level": "standard"}
        ),
        "list_my_knowledge_bases": lambda c, _: c.get("/api/knowledge-bases"),
        # The actor is a reader of « Mine »: even with that row, which a Guest may have since spec
        # 009, a Guest is refused (the organization's permission is checked first).
        "read_a_base_as_member": base_path("mine"),
    },
    "Utiliser l'agent RAG intégré (sur les bases dont on est membre)": {
        "start_rag_on_my_base": start_rag("mine"),
    },
    "Voir toutes les bases (métadonnées, FR-10) et les gérer : supprimer, désigner un "
    "Propriétaire de base, s'y ajouter soi-même": {
        "list_all_bases": lambda c, _: c.get("/api/knowledge-bases/administration"),
        "delete_any_base": lambda c, case: c.delete(f"/api/knowledge-bases/{case.bases['other']}"),
        "designate_base_owner": add_to_other(TARGET_MEMBER_EMAIL, "owner"),
        "add_oneself": add_to_other(ACTOR_EMAIL, "reader"),
    },
    "Changer le niveau de confidentialité de n'importe quelle base, dans les deux sens, même "
    "sans en être membre (FR-55)": {
        "level_to_confidential": set_level("other", "confidential"),
        "level_to_standard": set_level("secret", "standard"),
    },
    "Lire le contenu d'une base dont on n'est pas membre": {
        "list_documents": base_path("other", "/documents"),
        "search": search("other"),
        "start_rag": start_rag("other"),
        "download_original": lambda c, case: c.get(
            f"/api/knowledge-bases/{case.bases['other']}/documents/{uuid.uuid4()}/original"
        ),
    },
    "Choisir les modèles permis pour les bases confidentielles": {
        "permit_models_for_confidential": lambda c, _: c.put(
            "/api/organization/models",
            json={
                "allowed_model_ids": [DEFAULT_MODEL_ID],
                "default_model_id": DEFAULT_MODEL_ID,
                "confidential_model_ids": [DEFAULT_MODEL_ID],
            },
        ),
    },
    "Connecter son Drive": {
        "connect_drive": lambda c, _: c.post("/api/drive/authorizations"),
    },
    # spec 009 (the actions on one agent: `test_configured_agent_access.py`)
    "Utiliser les agents partagés nommément": {
        "list_configured_agents": lambda c, _: c.get("/api/configured-agents"),
    },
    "Créer un agent, en être propriétaire": {
        "create_configured_agent": lambda c, case: c.post(
            "/api/configured-agents",
            json={
                "kind": "rag",
                "name": "Juridique",
                "knowledge_base_ids": [str(case.bases["mine"])],
            },
        ),
    },
    "Vue de gestion, suppression, désignation d'un propriétaire": {
        "list_all_agents": lambda c, _: c.get("/api/configured-agents/administration"),
    },
    # spec 013
    "Voir sa propre dépense et sa limite": {
        "read_my_spending": lambda c, _: c.get("/api/organization/spending/me"),
    },
    "Voir la dépense de chaque personne, changer les limites": {
        "read_spending": lambda c, _: c.get("/api/organization/spending"),
        "change_spending_limits": lambda c, _: c.put(
            "/api/organization/spending/limits",
            json={"organization_limit_usd": 5, "member_limit_usd": 2, "guest_limit_usd": 0},
        ),
        # Even of an Owner: whoever sets the limits sets each person's (plan, « Écarts », 4).
        "change_limit_of_an_owner": lambda c, case: c.put(
            f"/api/organization/members/{case.targets['owner']}/spending-limit",
            json={"limit_usd": 5},
        ),
    },
    # spec 018 (the workflow of someone else: `test_workflow_rights.py`)
    "Créer un workflow, voir et lancer les siens": {
        "list_workflows": lambda c, _: c.get("/api/workflows"),
        "create_workflow": create_workflow,
        "list_workflow_models": lambda c, case: c.get(f"{my_workflow(c, case)}/models"),
        # spec 021 (what is asked and paid: `test_workflow_proposals.py`)
        "workflow_proposal_options": lambda c, _: c.get("/api/workflow-proposals/options"),
        "request_workflow_proposal": request_proposal,
    },
    # spec 020 (what each scope allows: `test_workflow_sharing.py`)
    "Partager un de ses workflows": {
        "set_workflow_sharing": lambda c, case: c.put(
            f"{my_workflow(c, case)}/sharing", json={"shared_with_organization": True}
        ),
        "share_workflow": lambda c, case: share_workflow(c, my_workflow(c, case)),
        "unshare_workflow": lambda c, case: unshare_workflow(c, case, my_workflow(c, case)),
    },
    # (what is seen, and on which workflow: `test_workflow_administration.py`)
    "Voir tous les workflows (métadonnées), en supprimer un, lui désigner un propriétaire": {
        "list_all_workflows": lambda c, _: c.get("/api/workflows/administration"),
        "designate_workflow_owner": lambda c, case: c.put(
            f"{my_workflow(c, case)}/owner", json={"user_id": str(case.targets["member"])}
        ),
    },
    # spec 022 (the sending itself, its refusals and its rights: `test_result_exports.py`,
    # `test_result_export_rights.py`; its route declares the same permission)
    "Envoyer le résultat d'une de ses exécutions vers Google": {
        "check_result_export": lambda c, case: c.get(f"{my_finished_run(c, case)}/exports/check"),
    },
    "Permettre ou couper l'envoi vers Google pour l'organisation": {
        "set_result_export": lambda c, _: c.put(
            "/api/organization/result-export", json={"enabled": True}
        ),
    },
    "Autoriser la lecture de ses courriels": {
        "connect_mail": lambda c, _: c.post("/api/drive/mail-authorizations"),
    },
    "Régler la lecture des courriels pour l'organisation": {
        "set_mail_access": lambda c, _: c.put(
            "/api/organization/mail-access", json={"mode": "off"}
        ),
    },
    "Autoriser la lecture de son agenda": {
        "connect_calendar": lambda c, _: c.post("/api/drive/calendar-authorizations"),
    },
    "Régler la lecture de l'agenda pour l'organisation": {
        "set_calendar_access": lambda c, _: c.put(
            "/api/organization/calendar-access", json={"mode": "off"}
        ),
    },
    # Spec 041 (FR-18, FR-19).
    "Autoriser l'envoi de courriels": {
        "connect_mail_sending": lambda c, _: c.post("/api/drive/mail-sending-authorizations"),
    },
    "Régler l'envoi de courriels pour l'organisation": {
        "get_mail_sending": lambda c, _: c.get("/api/organization/mail-sending"),
        "set_mail_sending": lambda c, _: c.put(
            "/api/organization/mail-sending",
            json={
                **{"mode": "off", "domain": None, "batch_limit": 30, "person_limit": 50},
                "organization_limit": 200,
            },
        ),
    },
    "Savoir qu'un accès de support est ouvert": {
        "list_open_support": lambda c, _: c.get("/api/organization/support"),
    },
    "Voir et remplacer le code de support, relire les demandes": {
        "list_support_requests": lambda c, _: c.get("/api/organization/support/requests"),
        "replace_support_code": lambda c, _: c.put("/api/organization/support/code"),
    },
}

# Spec 004: the actions on a knowledge base the actor is not a member of, refused with the answer
# of that base (plan « Réponses de refus »).
ACTIONS_ON_ANOTHER_BASE = frozenset(
    {
        "delete_any_base",
        "designate_base_owner",
        "add_oneself",
        "level_to_confidential",
        "level_to_standard",
        "list_documents",
        "search",
        "start_rag",
        "download_original",
    }
)


def refusal(role: str, action: str) -> tuple[int, dict[str, str]]:
    """❌: 403 `permission_denied`, except on a base the actor is not a member of, where the
    organization permission is held: the base does not exist for a Member (FR-4), an Owner or an
    Admin knows it and is told so (FR-13)."""
    if action not in ACTIONS_ON_ANOTHER_BASE or role == "guest":
        return 403, PERMISSION_DENIED
    if role == "member":
        return 404, KB_NOT_FOUND
    return 403, NOT_A_MEMBER


CASES = [
    (role, label, name) for label, actions in ACTIONS.items() for name in actions for role in ROLES
]


def test_every_row_of_the_matrix_is_tried() -> None:
    assert list(ACTIONS) == list(MATRIX)
    # 9 rows of spec 001, 3 of spec 003, 6 of spec 004, 1 of spec 006, 3 of spec 009,
    # 2 of spec 013, 1 of spec 018 (two actions of spec 021 in it), 1 of spec 020, 2 of spec 022,
    # 2 of spec 031, 2 of spec 029, 2 of spec 041
    assert len(MATRIX) == 37
    assert all(ACTIONS[label] for label in MATRIX)
    assert len(CASES) == len(set(CASES)) == 288  # 72 actions, 4 roles
    assert {name for actions in ACTIONS.values() for name in actions} >= ACTIONS_ON_ANOTHER_BASE


# --- one application for the module; one world per case ---


@pytest.fixture(scope="module")
def module_clock() -> FakeClock:
    return FakeClock()  # never advanced here: every session stays valid


@pytest.fixture(scope="module")
def module_google(module_clock: FakeClock) -> FakeGoogle:
    return FakeGoogle(module_clock)


@pytest.fixture(scope="module")
def browser(module_clock: FakeClock, module_google: FakeGoogle) -> Iterator[TestClient]:
    operators = "omar@forge.test"  # spec 031: without any, the support does not exist
    app = create_test_app(module_clock, module_google, support_operators=operators)
    with client_for(app) as client:
        yield client


def _user(conn: psycopg.Connection, key: str, now: datetime) -> uuid.UUID:
    user = uuid.uuid4()
    email = f"{key.replace('_', '-')}@acme.example"
    row = {
        "id": user,
        "google_sub": f"sub-{user}",
        "email": email,
        "email_normalized": email,
        "name": key.replace("_", " ").title(),
        "picture_url": None,
        "created_at": now,
        "last_login_at": now,
    }
    insert(conn, "users", row)
    return user


def _knowledge_base(
    conn: psycopg.Connection,
    org: uuid.UUID,
    name: str,
    level: str,
    members: dict[uuid.UUID, str],
    now: datetime,
) -> uuid.UUID:
    """A knowledge base of `org` and its members ({user: base role}); the first one created it."""
    base = uuid.uuid4()
    row = {
        "id": base,
        "organization_id": org,
        "name": name,
        "level": level,
        "created_by": next(iter(members)),
        "created_at": now,
        "updated_at": now,
    }
    insert(conn, "knowledge_bases", row)
    for user, role in members.items():
        member = {
            "organization_id": org,
            "knowledge_base_id": base,
            "user_id": user,
            "role": role,
            "added_as_admin_at": None,
            "created_at": now,
            "updated_at": now,
        }
        insert(conn, "knowledge_base_members", member)
    return base


def build_case(conn: psycopg.Connection, role: str, now: datetime) -> Case:
    """Acme with the actor (`role`), one other member of each role, one pending invitation of
    each role and three knowledge bases owned by the target Owner (« Mine »: the actor is a
    reader; « Other » and « Secret », confidential: the actor is not a member), in one
    transaction. Two Owners at least: leaving or demoting an Owner never meets the last-Owner
    rule (FR-28), which is not what this matrix is about."""
    actor = _user(conn, "actor", now)
    session_token, csrf_token = new_token(), new_token()
    session = {
        "token_hash": hash_token(session_token),
        "user_id": actor,
        "csrf_token": csrf_token,
        "created_at": now,
        "last_seen_at": now,
    }
    insert(conn, "sessions", session)
    targets = {r: _user(conn, f"target_{r}", now) for r in ROLES}
    org = uuid.uuid4()
    set_context(conn, org=org)
    insert(
        conn,
        "organizations",
        {"id": org, "name": "Acme", "created_at": now, **organization_rules()},
    )
    for user, member_role in [(actor, role), *((t, r) for r, t in targets.items())]:
        row = {
            "organization_id": org,
            "user_id": user,
            "role": member_role,
            "created_at": now,
            "updated_at": now,
        }
        insert(conn, "memberships", row)
    invitations = {r: uuid.uuid4() for r in ROLES}
    for r, invitation in invitations.items():
        row = {
            "id": invitation,
            "organization_id": org,
            "email_normalized": f"pending-{r}@acme.example",
            "role": r,
            "invited_by": targets["owner"],
            "created_at": now,
            "expires_at": now + timedelta(days=7),
            "status": "pending",
        }
        insert(conn, "invitations", row)
    owner = targets["owner"]
    bases = {
        "mine": _knowledge_base(
            conn, org, "Mine", "standard", {owner: "owner", actor: "reader"}, now
        ),
        "other": _knowledge_base(conn, org, "Other", "standard", {owner: "owner"}, now),
        "secret": _knowledge_base(conn, org, "Secret", "confidential", {owner: "owner"}, now),
    }
    conn.commit()
    return Case(org, actor, session_token, csrf_token, targets, invitations, bases)


@pytest.mark.parametrize(
    ("role", "label", "action"), CASES, ids=[f"{role}-{action}" for role, _, action in CASES]
)
def test_role_permission_matrix(
    clean_db: None,
    module_clock: FakeClock,
    browser: TestClient,
    role: str,
    label: str,
    action: str,
) -> None:
    with connect_test_database("TEST_DATABASE_URL") as conn:
        case = build_case(conn, role, module_clock.now())
    browser.cookies.set(SESSION_COOKIE, case.session_token)
    browser.headers[CSRF_HEADER] = case.csrf_token
    browser.headers[ORG_HEADER] = str(case.org)

    response = ACTIONS[label][action](browser, case)

    if MATRIX[label][role]:
        assert 200 <= response.status_code < 300, (response.status_code, response.text)
    else:
        assert (response.status_code, response.json()) == refusal(role, action), response.text


@pytest.mark.parametrize(
    "role,allowed", [("owner", True), ("admin", True), ("member", False), ("guest", False)]
)
def test_tool_server_permission_in_active_organization(
    clean_db: None, module_clock: FakeClock, browser: TestClient, role: str, allowed: bool
) -> None:
    with connect_test_database("TEST_DATABASE_URL") as conn:
        case = build_case(conn, role, module_clock.now())
    browser.cookies.set(SESSION_COOKIE, case.session_token)
    browser.headers[ORG_HEADER] = str(case.org)
    response = browser.get("/api/organization")
    assert response.status_code == 200
    assert ("tool_servers:manage" in response.json()["permissions"]) is allowed


@pytest.mark.parametrize("role", ["owner", "admin", "member", "guest"])
def test_conversation_permission_in_active_organization(
    clean_db: None, module_clock: FakeClock, browser: TestClient, role: str
) -> None:
    with connect_test_database("TEST_DATABASE_URL") as conn:
        case = build_case(conn, role, module_clock.now())
    browser.cookies.set(SESSION_COOKIE, case.session_token)
    browser.headers[ORG_HEADER] = str(case.org)
    response = browser.get("/api/organization")
    assert response.status_code == 200
    assert "conversations:manage_own" in response.json()["permissions"]


@pytest.mark.parametrize(
    "role,allowed", [("owner", True), ("admin", True), ("member", True), ("guest", False)]
)
def test_attachment_permission_in_active_organization(
    clean_db: None, module_clock: FakeClock, browser: TestClient, role: str, allowed: bool
) -> None:
    with connect_test_database("TEST_DATABASE_URL") as conn:
        case = build_case(conn, role, module_clock.now())
    browser.cookies.set(SESSION_COOKIE, case.session_token)
    browser.headers[ORG_HEADER] = str(case.org)
    response = browser.get("/api/organization")
    assert response.status_code == 200
    assert ("attachments:add" in response.json()["permissions"]) is allowed
