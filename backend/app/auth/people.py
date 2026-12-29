"""The person of a request, as its proof of identity gives them."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class Principal:
    """The person who makes the request, however they proved it."""

    user_id: UUID
    email: str
    email_normalized: str
    name: str
    picture_url: str | None


@dataclass(frozen=True)
class SessionPrincipal(Principal):
    """The signed-in user of a session. Holds its hash, never its token."""

    csrf_token: str
    session_token_hash: bytes
