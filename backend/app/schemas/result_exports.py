"""Sending the result of a workflow to Google Docs or Sheets: API contract (spec 022, plan
« Contrat API », ADR-0018).

GET  /api/workflow-runs/{run_id}/exports/check -> `ResultExportCheck` (`results:export`)
POST /api/workflow-runs/{run_id}/exports       -> body `ResultExportRequest`, 201
                                                  `ResultExportDone` (`results:export`)
GET  /api/conversations/{id}/messages/{id}/exports/check, POST …/exports -> the same for the result
                                                  of a Mission (spec 044): `MissionExportRequest`
PUT  /api/organization/result-export           -> body `ResultExportSetting`, 200
                                                  `ActiveOrganization` (`results:manage_export`)

The result comes back from the browser, sealed by Forge when it was sent (plan P1): the seal, not
the browser, says it is the result of this run, for this person. The titles of the sources are
read again from the database, never taken from here. The title and the result are untrusted: they
are never stored nor logged (FR-26), and the result is written to Google as text (FR-10).
"""

from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from app.schemas.workflows import WorkflowFinal

MAX_TITLE_LENGTH: Final = 200

# Mirrors of `tables.RESULT_EXPORT_KIND_VALUES` and `tables.RESULT_EXPORT_OUTCOME_VALUES`.
ResultExportKind = Literal["document", "spreadsheet"]
ResultExportOutcome = Literal["created", "refused", "unreachable", "uncertain"]

# Every refusal of a sending, in the order of the checks (plan P3), then the outcomes of the call
# to Google that are not a creation (plan P5). `permission_denied` is the common one.
ResultExportErrorCode = Literal[
    "workflow_run_not_found",  # not mine, elsewhere, not over: as if it did not exist
    "conversation_not_found",  # the same, of the result of a Mission (spec 044)
    "result_not_recognized",  # the seal does not match
    "result_export_disabled",  # the organization stopped it (FR-14)
    "result_has_no_table",  # Sheets without any table
    "result_confidential",  # a base of the run is confidential now (FR-13)
    "result_access_lost",  # a base or a cited document is no longer readable, or in doubt (FR-12)
    "export_not_authorized",  # no authorization to send yet (FR-17)
    "export_reconnect_required",  # the authorization must be given again
    "result_export_in_progress",  # one sending at a time, one file per confirmation (FR-6)
    "result_too_large",
    "export_refused",  # Google said no (FR-23)
    "export_unreachable",  # Google could not be reached: nothing was created (FR-23)
    "export_uncertain",  # cut after the request left: the file may exist (FR-24)
]
# Why sending is not possible, known before the confirmation opens (without calling Google).
ResultExportBlock = Literal["result_confidential", "result_export_disabled", "result_access_lost"]


def _no_control(value: str) -> str:
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in value):
        raise ValueError("a title holds no control character")
    return value


Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE_LENGTH),
    AfterValidator(_no_control),
]
# What `drive/export.py` returns, checked again here: `https`, host `docs.google.com`.
GoogleFileUrl = Annotated[str, StringConstraints(pattern=r"^https://docs\.google\.com/[^\s]*$")]


class MissionExportRequest(BaseModel):
    """A confirmed sending (FR-2): the kind, the title the person kept or wrote, the sources or
    not, the identifier of this confirmation (FR-6). The result of a Mission is kept: it is read
    again, never taken from the browser (spec 044)."""

    model_config = ConfigDict(extra="forbid")

    kind: ResultExportKind
    title: Title
    with_sources: bool
    confirmation_id: UUID


class ResultExportRequest(MissionExportRequest):
    """Of a workflow, with its sealed result."""

    result: WorkflowFinal


class ResultExportDone(BaseModel):
    """The file created, to open in Google (AC-1). Never kept by Forge."""

    url: GoogleFileUrl
    kind: ResultExportKind


class ResultExportCheck(BaseModel):
    """Before the confirmation: may this result be sent, and why not; is my authorization to send
    already given (`authorized`)."""

    allowed: bool
    reason: ResultExportBlock | None
    authorized: bool


class ResultExportSetting(BaseModel):
    """Allow or stop the sending to Google for the whole organization (FR-14)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
