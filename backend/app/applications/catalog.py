"""The reviewed list of the applications (spec 051, FR-2, FR-5).

`DELIVERED`: each one works in Forge and has its tests; the interface has its words, its icon and
its action. `PLANNED`: not delivered, shown to administrators only, with what stands in the way.
`docs/connecteurs.md` says the rest of each one, and a test compares the two.

To add one: its key in `ApplicationKey`, its state in `services/applications.py`, its words in the
interface, its line in the document, then remove it from `PLANNED`.
"""

from typing import Final, get_args

from app.schemas.applications import ApplicationKey, PlannedApplication

DELIVERED: Final[tuple[ApplicationKey, ...]] = get_args(ApplicationKey)

PLANNED: Final[tuple[PlannedApplication, ...]] = tuple(
    PlannedApplication.model_validate({"name": name, "family": family, "reason": reason})
    for family, reason, names in (
        ("databases", "next", ("PostgreSQL", "Supabase")),
        ("databases", "account", ("BigQuery", "Snowflake", "SQL Server")),
        ("databases", "to_study", ("MySQL", "MariaDB", "MongoDB")),
        ("public_data", "to_study", ("INSEE", "Eurostat", "Banque mondiale")),
        ("public_data", "to_study", ("Portails ouverts de Côte d'Ivoire",)),
        ("files", "account", ("OneDrive", "SharePoint", "Dropbox", "Box")),
        ("communication", "account", ("Outlook", "Microsoft Teams", "Slack")),
        ("work", "account", ("Notion", "Jira", "Confluence", "Linear", "Trello", "Asana")),
        ("work", "account", ("GitHub", "GitLab")),
        ("business", "account", ("Airtable", "HubSpot", "Salesforce", "Odoo")),
        ("business", "account", ("n8n", "Make", "Zapier")),
    )
    for name in names
)
