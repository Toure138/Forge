"""The browser copilot: API contract (spec 042, plan « Contrat API »).

A page is untrusted text, written by someone else. It comes with a question and is never kept: only
its site and its level stay with the question (FR-23).
"""

import re
from datetime import datetime
from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    model_validator,
)

from app.schemas.agents import RagFinal
from app.schemas.forge import ActionKind
from app.schemas.models import ModelId

CopilotAccess = Literal["off", "standard", "confidential"]
PageLevel = Literal["standard", "confidential"]

MAX_PAGE_LENGTH: Final = 60_000
MAX_FORBIDDEN_SITES: Final = 200
MAX_COPILOT_BASES: Final = 10

# A host name as a browser writes it, with its port if it has one: never an address (FR-5).
PageSite = Annotated[
    str,
    StringConstraints(max_length=253, pattern=r"^[a-z0-9-]+(\.[a-z0-9-]+)*(:[0-9]{1,5})?$"),
]


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


# --- links ---

# SHA-256 in base64url without padding (S256), and the secret it was made from.
Challenge = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]
Secret = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43,128}$")]
BrowserName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class CopilotLinkCreate(ClosedModel):
    name: BrowserName
    challenge: Challenge
    may_act: StrictBool = False  # spec 043 (FR-19)


class CopilotLinkCode(ClosedModel):
    """The code that the page of Forge hands to the extension, once."""

    id: UUID
    code: str
    expires_at: datetime


class CopilotClaim(ClosedModel):
    code: Secret
    verifier: Secret


class CopilotToken(ClosedModel):
    token: str


class CopilotLink(ClosedModel):
    id: UUID
    name: str
    created_at: datetime
    last_used_at: datetime
    may_act: StrictBool


# --- the setting of an organization ---


class CopilotSetting(ClosedModel):
    access: CopilotAccess


_SCHEME: Final = re.compile(r"^[a-z][a-z0-9+.-]*://")


def forbidden_site(typed: str) -> str:
    """The site that a person means by what they typed or pasted: the host alone, in lower case,
    without `www.`; it stands for its sub-domains too. `ValueError` when it is not one."""
    host = _SCHEME.sub("", typed.strip().lower())
    host = re.split(r"[/?#]", host, maxsplit=1)[0].rpartition("@")[2]
    host = re.sub(r":[0-9]*$", "", host).rstrip(".")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise ValueError("not a site") from None
    host = host.removeprefix("www.")
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host):
        raise ValueError("not a site")
    return host


ForbiddenSite = Annotated[str, StringConstraints(max_length=253), AfterValidator(forbidden_site)]


class CopilotSites(ClosedModel):
    sites: Annotated[list[ForbiddenSite], Field(max_length=MAX_FORBIDDEN_SITES)]


def action_site(typed: str) -> str:
    """The one site that is meant, with its port if it has one: it does not stand for its
    sub-domains, where others may write (spec 043, FR-1)."""
    port = re.search(r":([0-9]{1,5})$", re.split(r"[/?#]", _SCHEME.sub("", typed.strip()))[0])
    host = forbidden_site(typed)
    return host if port is None or port[1] in ("443", "80") else f"{host}:{int(port[1])}"


ActionSite = Annotated[str, StringConstraints(max_length=253), AfterValidator(action_site)]


class CopilotActionsSetting(ClosedModel):
    enabled: StrictBool
    sites: Annotated[list[ActionSite], Field(max_length=MAX_FORBIDDEN_SITES)]


# --- what the extension reads ---


class CopilotOrganization(ClosedModel):
    id: UUID
    name: str


class CopilotBase(ClosedModel):
    id: UUID
    name: str
    confidential: StrictBool


class CopilotSetup(ClosedModel):
    access: CopilotAccess
    forbidden_sites: list[str]  # those of Forge and of the organization
    knowledge_bases: list[CopilotBase]
    # Spec 043: what the organization, the role and this link allow together; the sites, else none.
    may_act: StrictBool
    needs_new_link: StrictBool  # all but the link allow it
    action_sites: list[str]


class CopilotScope(ClosedModel):
    knowledge_base_ids: Annotated[list[UUID], Field(max_length=MAX_COPILOT_BASES)] = []
    confidential_page: StrictBool = False


# --- a question ---


class CopilotChoice(CopilotScope):
    """A question about to be sent (spec 040, FR-20). `with_page`: nothing else is said of it."""

    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)
    ]
    with_page: StrictBool = False
    thread_id: UUID | None = None


class CopilotDirection(ClosedModel):
    """`forge`: what the question asks for is done in Forge, not here; null: it is answered. Nothing
    is said of what would be found there."""

    forge: ActionKind | Literal["mission"] | None


class PageInput(ClosedModel):
    site: PageSite
    title: str = Field(max_length=300)
    text: str = Field(min_length=1, max_length=MAX_PAGE_LENGTH)
    level: PageLevel


class CopilotAsk(ClosedModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000)
    ]
    page: PageInput | None
    # Those of a NEW conversation; omitted, or the same, for the next questions.
    knowledge_base_ids: Annotated[list[UUID], Field(max_length=MAX_COPILOT_BASES)] | None = None
    model_id: ModelId | None = None
    thread_id: UUID | None = None

    @model_validator(mode="after")
    def _something_to_answer_from(self) -> Self:
        if self.thread_id is None and self.page is None and not self.knowledge_base_ids:
            raise ValueError("a page or a knowledge base is required")
        if len(set(self.knowledge_base_ids or [])) != len(self.knowledge_base_ids or []):
            raise ValueError("a knowledge base is named twice")
        return self


class PageExcerpt(ClosedModel):
    n: int = Field(ge=1)
    text: str  # untrusted


class CopilotFinal(RagFinal):
    """`RagFinal`, with the extracts of the page that the answer cites: sent once, never kept.
    Their numbers are not in `citations`."""

    page_excerpts: list[PageExcerpt]


class CopilotCitation(ClosedModel):
    thread_id: UUID
    message_id: UUID
    n: int = Field(ge=1, strict=True)
