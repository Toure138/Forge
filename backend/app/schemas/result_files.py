"""A result as a Word or PowerPoint file: API contract (spec 036, plan P8).

GET  /api/conversations/{conversation_id}/messages/{message_id}/file -> `ResultFileCheck`
POST /api/conversations/{conversation_id}/messages/{message_id}/file -> body `ResultFileRequest`,
                                                                        200 the file
GET  /api/workflow-runs/{run_id}/file -> `ResultFileCheck`
POST /api/workflow-runs/{run_id}/file -> body `RunFileRequest`, 200 the Word file
                                         (all four: `results:download`)
PUT  /api/organization/result-files   -> body `ResultFilesSetting`, 200 `ActiveOrganization`
                                         (`results:manage_export`)

The result of the Analyst or of a Mission is read again from the database. That of a workflow, which
is not kept, comes back from the browser with the seal of Forge, as for a sending to Google (spec
022). The title is the person's: never stored nor logged.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.result_exports import Title
from app.schemas.workflows import WorkflowFinal

ResultFileFormat = Literal["word", "slides"]

ResultFileErrorCode = Literal[
    "result_files_disabled",  # the organization stopped them (FR-15)
    "conversation_not_found",  # not mine, elsewhere, or no result there: as if it did not exist
    "workflow_run_not_found",
    "result_not_recognized",  # the seal does not match
    "result_not_a_presentation",  # asked as slides, but its plan is not a presentation
    "result_access_lost",  # a base or a cited document is no longer readable, or in doubt (FR-13)
    "result_too_large",
    "presentation_too_long",  # more than 25 slides (FR-6): `slides` says how many
    "result_file_failed",  # reopened, the file did not say what the result says (FR-10)
]


class ResultFileCheck(BaseModel):
    """Before the download: does the result come from a confidential base (FR-14), and the title
    proposed, taken from the result, never from the request; null for a workflow, whose result
    Forge does not have."""

    confidential: bool
    title: str | None


class ResultFileRequest(BaseModel):
    """`with_sources`: a presentation always shows its own (FR-6)."""

    model_config = ConfigDict(extra="forbid")

    format: ResultFileFormat
    title: Title
    with_sources: bool = True


class RunFileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    with_sources: bool = True
    result: WorkflowFinal


class ResultFilesSetting(BaseModel):
    """Allow or stop the files made from a result for the whole organization (FR-15)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
