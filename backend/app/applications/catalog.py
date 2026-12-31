"""The reviewed list of the applications (spec 051, FR-2, FR-5).

`DELIVERED`: each one works in Forge and has its tests; the interface has its words, its icon and
its action. `PLANNED`: not delivered, shown to administrators only, with what stands in the way.
`KEYED` (spec 055): the official MCP server of its publisher takes a key; an administrator adds it.
`docs/connecteurs.md` says the rest of each one, and a test compares the two.

To add one: its key in `ApplicationKey`, its state in `services/applications.py`, its words in the
interface, its line in the document, then remove it from `PLANNED`.
"""

from dataclasses import dataclass
from typing import Final, get_args

from app.schemas.applications import ApplicationKey, PlannedApplication, PlannedFamily

DELIVERED: Final[tuple[ApplicationKey, ...]] = get_args(ApplicationKey)


@dataclass(frozen=True)
class Keyed:
    name: str
    family: PlannedFamily
    guide: str
    url: str | None = None
    example: str | None = None  # of an address that each organization has


# Read at each publisher on 2026-12-31; every `url` answered then that it needs a key.
KEYED: Final = (
    Keyed(
        "GitHub",
        "work",
        "https://docs.github.com/en/copilot/how-tos/copilot-in-your-ide/customize-copilot/"
        "extend-copilot-with-tools-and-context/set-up-the-github-mcp-server",
        url="https://api.githubcopilot.com/mcp/",
    ),
    Keyed(
        "Notion",
        "work",
        "https://developers.notion.com/guides/mcp/get-started-with-mcp",
        url="https://mcp.notion.com/mcp",
    ),
    Keyed(
        "Jira et Confluence",
        "work",
        "https://support.atlassian.com/atlassian-rovo-mcp-server/docs/"
        "configuring-authentication-via-api-token/",
        url="https://mcp.atlassian.com/v2/mcp",
    ),
    # The other address of Linear also writes.
    Keyed(
        "Linear",
        "work",
        "https://linear.app/docs/mcp",
        url="https://mcp.linear.app/mcp/readonly",
    ),
    Keyed(
        "Airtable",
        "business",
        "https://airtable.com/developers/agents/mcp/other",
        url="https://mcp.airtable.com/mcp",
    ),
    Keyed(
        "Zapier",
        "business",
        "https://docs.zapier.com/mcp/get-started/connect/other",
        url="https://mcp.zapier.com/api/v1/connect",
    ),
    Keyed(
        "Make",
        "business",
        "https://developers.make.com/mcp-server/make-mcp-server",
        example="https://eu2.make.com/mcp/v2",
    ),
    Keyed(
        "n8n",
        "business",
        "https://docs.n8n.io/connect/connect-to-n8n-mcp-server",
        example="https://exemple.app.n8n.cloud/mcp-server/http",
    ),
    Keyed(
        "Odoo",
        "business",
        "https://www.odoo.com/documentation/20.0/applications/productivity/ai/mcp_server.html",
        example="https://exemple.odoo.com/mcp",
    ),
    Keyed(
        "Snowflake",
        "databases",
        "https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-agents-mcp",
        example="https://exemple.snowflakecomputing.com/api/v2/databases/BASE/schemas/SCHEMA/"
        "mcp-servers/NOM",
    ),
)

PLANNED: Final[tuple[PlannedApplication, ...]] = tuple(
    PlannedApplication.model_validate({"name": name, "family": family, "reason": reason})
    for family, reason, names in (
        ("databases", "person", ("BigQuery",)),
        ("databases", "account", ("SQL Server",)),
        ("databases", "to_study", ("MySQL", "MariaDB", "MongoDB")),
        ("public_data", "to_study", ("INSEE", "Eurostat", "Banque mondiale")),
        ("public_data", "to_study", ("Portails ouverts de Côte d'Ivoire",)),
        ("files", "person", ("OneDrive", "SharePoint", "Dropbox", "Box")),
        ("communication", "person", ("Outlook", "Microsoft Teams", "Slack")),
        ("work", "person", ("Trello", "Asana", "GitLab")),
        ("business", "person", ("HubSpot", "Salesforce")),
    )
    for name in names
)
