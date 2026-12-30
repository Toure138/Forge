"""The browsers linked to the copilot (spec 042): what the extension and the page of Forge do, for
the tests."""

import base64
import hashlib
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage

from app.auth.sessions import hash_token, new_token
from tests.factories import CSRF_HEADER, KnowledgeBase, Person, World

QUESTION = "Quel est le plafond des achats ?"
VERIFIER = "secret-of-the-extension-0123456789-abcdefghij"


def challenge_of(verifier: str = VERIFIER) -> str:
    """S256, as the extension makes it."""
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def add_link(
    world: World, person: Person, name: str = "Chrome de travail", *, may_act: bool = False
) -> str:
    """A browser already linked to `person`: its token."""
    token, now = new_token(), world.now
    world.execute(
        world.acme,
        "INSERT INTO copilot_links (id, user_id, name, challenge, code_hash, code_expires_at,"
        " token_hash, claimed_at, last_used_at, created_at, may_act)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        uuid.uuid4(),
        person.id,
        name,
        hashlib.sha256(VERIFIER.encode()).digest(),
        hash_token(new_token()),
        now,
        hash_token(token),
        now,
        now,
        now,
        may_act,
    )
    return token


def as_browser(client: TestClient, token: str) -> TestClient:
    """`client` as the extension calls Forge: its link, no cookie, no CSRF token."""
    client.cookies.clear()
    del client.headers[CSRF_HEADER]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def linked_browser(
    world: World,
    person: Person,
    org: uuid.UUID | None,
    *,
    may_act: bool = False,
    **options: Any,
) -> TestClient:
    token = add_link(world, person, may_act=may_act)
    return as_browser(world.client_as(person, org, **options), token)


def allow_acting(world: World, org: uuid.UUID, *sites: str) -> None:
    """The copilot, and what it may do on a page (spec 043), as an administrator sets them."""
    allow(world, org)
    world.execute(org, "UPDATE organizations SET copilot_acts = true WHERE id = %s", org)
    for site in sites:
        world.execute(org, "INSERT INTO copilot_action_sites VALUES (%s, %s)", org, site)


def allow(world: World, org: uuid.UUID, access: str = "confidential") -> None:
    world.execute(org, "UPDATE organizations SET copilot_access = %s WHERE id = %s", access, org)


def page(**fields: Any) -> Mapping[str, Any]:
    return {
        "site": "guide.example.com",
        "title": "Guide des achats",
        "text": "Le plafond des achats sans devis est de 800 euros.",
        "level": "standard",
        **fields,
    }


def ask(
    browser: TestClient,
    shared: Mapping[str, Any] | None,
    *,
    question: str = QUESTION,
    bases: Sequence[KnowledgeBase] | None = None,
    **more: Any,
) -> httpx.Response:
    """`POST /api/copilot/ask`, as the panel of the extension does."""
    body = {"question": question, "page": shared, **more}
    if bases is not None:
        body["knowledge_base_ids"] = [str(kb.id) for kb in bases]
    return browser.post("/api/copilot/ask", json=body)


def cites_all(messages: list[BaseMessage]) -> str:
    """A fake model that cites every extract it is given, in order; elsewhere (the search question
    of a follow-up), it says the same thing."""
    ids = re.findall(r'<passage id="([0-9a-f]{8})"', str(messages[-1].content))
    return " ".join(["Le plafond est de 800 euros", *(f"[{found}]" for found in ids)]) + "."


# --- acting on a page (spec 043) ---

FORM_SITE = "crm.example.com"
ELEMENTS: Sequence[Mapping[str, Any]] = (
    {"n": 1, "kind": "text", "label": "Raison sociale"},
    {"n": 2, "kind": "text", "label": "Référence du contrat"},
    {"n": 3, "kind": "long_text", "label": "Commentaire"},
    {"n": 4, "kind": "button", "label": "Envoyer"},
    {"n": 5, "kind": "text", "label": "Mot de passe", "blocked": True},
)


def form(**fields: Any) -> Mapping[str, Any]:
    return page(site=FORM_SITE, title="Nouveau client", text="Nouveau client. Envoyer.", **fields)


def propose(
    browser: TestClient,
    shared: Mapping[str, Any] | None = None,
    *,
    question: str = "Remplis ce formulaire pour la société Pangolin",
    bases: Sequence[KnowledgeBase] = (),
    **more: Any,
) -> httpx.Response:
    """`POST /api/copilot/actions`, as the panel of the extension does."""
    body = {
        "question": question,
        "page": form() if shared is None else shared,
        "elements": ELEMENTS,
        "knowledge_base_ids": [str(kb.id) for kb in bases],
        **more,
    }
    return browser.post("/api/copilot/actions", json=body)
