"""External MCP server contracts (spec 024, P12)."""

import re
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

ToolServerLevel = Literal["standard", "confidential"]
ToolKind = Literal["read", "action"]
# Spec 054 (FR-10): computed from the last real test, never stored.
ToolServerState = Literal["configured", "connected", "expired", "disabled"]
ToolServerTest = Literal["connected", "unauthorized", "unreachable", "incompatible"]
# Spec 056: one key for everyone, or the account of each person.
ToolSignIn = Literal["shared", "person"]
# Mine, at a server where each person connects.
ToolConnection = Literal["none", "connected", "reconnect"]
# What comes back from the publisher, through the browser.
ToolConnectionResult = Literal["connected", "denied", "expired", "error"]
ToolUnusableReason = Literal[
    "name_invalid", "name_reserved", "description_too_long", "schema_too_long", "schema_unsupported"
]
ServerName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
ServerUrl = Annotated[str, StringConstraints(min_length=1, max_length=2048)]
RegistryName = Annotated[
    str, StringConstraints(max_length=241, pattern=r"^[A-Za-z0-9.-]+/[A-Za-z0-9._-]+$")
]
Fingerprint = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


def _validate_secret(secret: SecretStr) -> SecretStr:
    if not re.fullmatch(r"[\x21-\x7e]{1,4096}", secret.get_secret_value()):
        raise ValueError("Secret must contain 1 to 4096 visible ASCII characters.")
    return secret


SecretInput = Annotated[SecretStr, AfterValidator(_validate_secret)]
ClientId = Annotated[str, StringConstraints(pattern=r"^[\x21-\x7e]{1,512}$")]


class ToolServerInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    name: ServerName
    url: ServerUrl
    level: ToolServerLevel
    secret: SecretInput | None = None
    # Found in the registry (spec 054): checked against its entry.
    registry_name: RegistryName | None = None
    sign_in: ToolSignIn = "shared"
    # The application that the administrator declared at the publisher, when it needs one.
    client_id: ClientId | None = None
    client_secret: SecretInput | None = None

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if self.sign_in == "person" and self.secret is not None:
            raise ValueError("One key for everyone, or the account of each person.")
        if self.sign_in == "shared" and self.client_id is not None:
            raise ValueError("An application serves the account of each person only.")
        if self.client_id is None and self.client_secret is not None:
            raise ValueError("The secret of an application comes with its identifier.")
        return self


class ToolServerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    name: ServerName | None = None
    url: ServerUrl | None = None
    level: ToolServerLevel | None = None
    disabled: bool | None = None


class ToolServerSecret(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    secret: SecretInput


class ToolSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    open: bool
    kind: ToolKind
    fingerprint: Fingerprint


class ToolVersion(BaseModel):
    description: str
    input_schema_text: str
    fingerprint: Fingerprint


class ToolView(ToolVersion):
    name: str
    declares_read_only: bool | None
    present: bool
    unusable_reason: ToolUnusableReason | None
    open: bool
    kind: ToolKind
    changed: bool
    approved: ToolVersion | None


class ToolServerEntry(BaseModel):
    """Its entry in the registry: the version when it was added, and that of today."""

    name: str
    version_added: str | None
    version: str | None
    withdrawn: bool


class ToolServerAdmin(BaseModel):
    id: UUID
    name: str
    url: str
    host: str
    level: ToolServerLevel
    secret_set: bool
    host_allowed: bool
    tools: list[ToolView]
    state: ToolServerState
    disabled: bool
    tested_at: datetime | None
    test: ToolServerTest | None
    # What it also declares, and that Forge does not use; None: not declared, or not known.
    resource_count: int | None
    prompt_count: int | None
    registry: ToolServerEntry | None
    sign_in: ToolSignIn
    # Of who asks, never of anyone else; null when one key serves everyone.
    connection: ToolConnection | None
    scopes: list[str]  # what each person is asked to agree to

    @property
    def is_on(self) -> bool:
        """Neither switched off here, nor on a host that the operator took back."""
        return self.host_allowed and not self.disabled

    @property
    def is_ready(self) -> bool:
        """On, and the person who asks has what it needs from them (spec 056, FR-7)."""
        return self.is_on and self.connection in (None, "connected")


class ToolServersAdmin(BaseModel):
    available: bool
    allowed_hosts: list[str]
    max_servers: int = Field(gt=0)
    # To copy at a publisher that needs an application; null when it is not configured.
    redirect_uri: str | None
    servers: list[ToolServerAdmin]


class ToolChoice(BaseModel):
    name: str
    description: str
    kind: ToolKind


class ToolServerChoice(BaseModel):
    id: UUID
    name: str
    host: str
    level: ToolServerLevel
    tools: list[ToolChoice]
    connection: ToolConnection | None


class ToolServerChoices(BaseModel):
    available: bool
    servers: list[ToolServerChoice]


ExternalCallOutcome = Literal[
    "succeeded",
    "truncated",
    "timed_out",
    "failed",
    "refused_by_limit",
    "refused_by_person",
    "withdrawn",
    "expired",
    "awaiting_confirmation",
]


class ConfirmationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "refuse"]


class ToolServerIdentity(BaseModel):
    name: str
    host: str


class ToolServerMetadata(ToolServerIdentity):
    id: UUID


class ExternalArgument(BaseModel):
    name: str
    value: str


class ExternalCallEvent(BaseModel):
    call_id: str
    tool: str
    kind: ToolKind
    arguments: list[ExternalArgument]
    status: Literal["sent", "ended"]
    outcome: ExternalCallOutcome | None = None

    @model_validator(mode="after")
    def _ended_has_outcome(self) -> Self:
        if (self.status == "ended") != (self.outcome is not None):
            raise ValueError("An ended call must have an outcome, and a sent call cannot.")
        return self


class ConfirmationEvent(BaseModel):
    confirmation_id: UUID
    server: ToolServerIdentity
    tool: str
    description: str
    arguments: list[ExternalArgument]
    expires_at: datetime


class ExternalToolsNotice(BaseModel):
    code: Literal["external_tools_unavailable"] = "external_tools_unavailable"
    reason: Literal["removed", "not_allowed", "unreachable", "not_connected"]
