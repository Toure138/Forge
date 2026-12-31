"""The reviewed list of the applications (spec 051, FR-2, FR-5).

`DELIVERED`: each one works in Forge and has its tests; the interface has its words, its icon and
its action. `PLANNED`: not delivered, shown to administrators only, with what stands in the way.
`PLUGGABLE` (specs 055 and 056): the official MCP server of its publisher; an administrator adds
it, with one key for everyone, or for each person to connect with their own account.
`docs/connecteurs.md` says the rest of each one, and a test compares the two.

To add one: its key in `ApplicationKey`, its state in `services/applications.py`, its words in the
interface, its line in the document, then remove it from `PLANNED`.
"""

from dataclasses import dataclass
from typing import Final, get_args

from app.schemas.applications import ApplicationKey, PlannedApplication, PlannedFamily
from app.schemas.tool_servers import ToolSignIn

DELIVERED: Final[tuple[ApplicationKey, ...]] = get_args(ApplicationKey)


@dataclass(frozen=True)
class Pluggable:
    """`key_guide`: how to make the key, when one is taken. `app_guide`: how to declare Forge, when
    the publisher does not let it declare itself. `example`: of an address that each
    organization has."""

    name: str
    family: PlannedFamily
    sign_ins: tuple[ToolSignIn, ...]  # the first one is proposed
    url: str | None = None
    example: str | None = None
    key_guide: str | None = None
    app_guide: str | None = None


_BOTH: Final[tuple[ToolSignIn, ...]] = ("person", "shared")
# Read at each publisher on 2026-12-31. Every `url` answered then that it needs a key or an
# account; what each one says of its connection was read then too.
PLUGGABLE: Final = (
    Pluggable(
        "GitHub",
        "work",
        # Its key is simpler: for accounts, an application must be declared.
        ("shared", "person"),
        url="https://api.githubcopilot.com/mcp/",
        key_guide="https://docs.github.com/en/copilot/how-tos/copilot-in-your-ide/"
        "customize-copilot/extend-copilot-with-tools-and-context/set-up-the-github-mcp-server",
        app_guide="https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/"
        "creating-an-oauth-app",
    ),
    Pluggable(
        "GitLab",
        "work",
        ("person",),
        url="https://gitlab.com/api/v4/mcp",
    ),
    Pluggable(
        "Notion",
        "work",
        _BOTH,
        url="https://mcp.notion.com/mcp",
        key_guide="https://developers.notion.com/guides/mcp/get-started-with-mcp",
    ),
    Pluggable(
        "Jira et Confluence",
        "work",
        _BOTH,
        url="https://mcp.atlassian.com/v2/mcp",
        key_guide="https://support.atlassian.com/atlassian-rovo-mcp-server/docs/"
        "configuring-authentication-via-api-token/",
    ),
    Pluggable("Trello", "work", ("person",), url="https://mcp.trello.com/v1"),
    # The other address of Linear also writes.
    Pluggable(
        "Linear",
        "work",
        _BOTH,
        url="https://mcp.linear.app/mcp/readonly",
        key_guide="https://linear.app/docs/mcp",
    ),
    Pluggable(
        "Asana",
        "work",
        ("person",),
        url="https://mcp.asana.com/v2/mcp",
        app_guide="https://developers.asana.com/docs/integrating-with-asanas-mcp-server",
    ),
    Pluggable(
        "Slack",
        "communication",
        ("person",),
        url="https://mcp.slack.com/mcp",
        app_guide="https://docs.slack.dev/ai/slack-mcp-server/",
    ),
    Pluggable(
        "Dropbox",
        "files",
        ("person",),
        url="https://mcp.dropbox.com/mcp",
        app_guide="https://help.dropbox.com/integrations/connect-dropbox-mcp-server",
    ),
    Pluggable(
        "Box",
        "files",
        ("person",),
        url="https://mcp.box.com/",
        app_guide="https://developer.box.com/guides/box-mcp/remote",
    ),
    Pluggable(
        "HubSpot",
        "business",
        ("person",),
        url="https://mcp.hubspot.com/",
        app_guide="https://developers.hubspot.com/docs/apps/developer-platform/build-apps/"
        "integrate-with-the-remote-hubspot-mcp-server",
    ),
    Pluggable(
        "Salesforce",
        "business",
        ("person",),
        url="https://api.salesforce.com/platform/mcp/v1/platform/sobject-reads",
        app_guide="https://developer.salesforce.com/docs/platform/hosted-mcp-servers/guide/"
        "create-external-client-app.html",
    ),
    Pluggable(
        "Airtable",
        "business",
        _BOTH,
        url="https://mcp.airtable.com/mcp",
        key_guide="https://airtable.com/developers/agents/mcp/other",
    ),
    Pluggable(
        "Zapier",
        "business",
        _BOTH,
        url="https://mcp.zapier.com/api/v1/connect",
        key_guide="https://docs.zapier.com/mcp/get-started/connect/other",
    ),
    Pluggable(
        "Make",
        "business",
        ("shared",),
        example="https://eu2.make.com/mcp/v2",
        key_guide="https://developers.make.com/mcp-server/make-mcp-server",
    ),
    Pluggable(
        "n8n",
        "business",
        ("shared",),
        example="https://exemple.app.n8n.cloud/mcp-server/http",
        key_guide="https://docs.n8n.io/connect/connect-to-n8n-mcp-server",
    ),
    Pluggable(
        "Odoo",
        "business",
        ("shared",),
        example="https://exemple.odoo.com/mcp",
        key_guide="https://www.odoo.com/documentation/20.0/applications/productivity/ai/"
        "mcp_server.html",
    ),
    Pluggable(
        "Snowflake",
        "databases",
        ("shared",),
        example="https://exemple.snowflakecomputing.com/api/v2/databases/BASE/schemas/SCHEMA/"
        "mcp-servers/NOM",
        key_guide="https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-mcp",
    ),
)


@dataclass(frozen=True)
class SignIn:
    """What Forge knows of the connection of a server, by its host (spec 056, FR-9). `hosts`: of
    its publisher, where it may send a person and their agreement. `scopes`: what is asked, in the
    place of all that the server offers. `query`: what the publisher wants besides."""

    hosts: tuple[str, ...]
    scopes: tuple[str, ...] = ()
    query: str = ""


SIGN_INS: Final[dict[str, SignIn]] = {
    "api.githubcopilot.com": SignIn(("github.com",)),
    "mcp.trello.com": SignIn(("auth.atlassian.com",)),
    "mcp.asana.com": SignIn(("app.asana.com",)),
    "mcp.slack.com": SignIn(
        ("slack.com",),
        scopes=(
            "search:read.public",
            "search:read.private",
            "search:read.mpim",
            "search:read.im",
            "search:read.files",
            "search:read.users",
            "files:read",
            "channels:history",
            "groups:history",
            "mpim:history",
            "im:history",
            "users:read",
        ),
    ),
    "mcp.dropbox.com": SignIn(
        ("www.dropbox.com", "api.dropboxapi.com"),
        scopes=(
            "account_info.read",
            "files.metadata.read",
            "files.content.read",
            "sharing.read",
            "file_requests.read",
        ),
        query="token_access_type=offline",  # else nothing renews the connection
    ),
    "mcp.box.com": SignIn(("api.box.com", "account.box.com")),
    "api.salesforce.com": SignIn(("login.salesforce.com",)),
    "mcp.airtable.com": SignIn(("airtable.com",)),
}

PLANNED: Final[tuple[PlannedApplication, ...]] = tuple(
    PlannedApplication.model_validate({"name": name, "family": family, "reason": reason})
    for family, reason, names in (
        ("databases", "account", ("BigQuery", "SQL Server")),
        ("databases", "to_study", ("MySQL", "MariaDB", "MongoDB")),
        ("public_data", "to_study", ("INSEE", "Eurostat", "Banque mondiale")),
        ("public_data", "to_study", ("Portails ouverts de Côte d'Ivoire",)),
        ("files", "account", ("OneDrive", "SharePoint")),
        ("communication", "account", ("Outlook", "Microsoft Teams")),
    )
    for name in names
)
