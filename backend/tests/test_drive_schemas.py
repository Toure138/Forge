"""Drive connector: API contract (spec 006, T022; plan « Schémas Pydantic »).

The Drive identifier is validated by its pattern wherever it enters or leaves the API (AC-48,
P13); every status, reason and result is a closed list (AC-65), identical to the plan's and, where
the database holds it, to the CHECK constraints of `app/db/tables.py`.
"""

from typing import Any, get_args
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from app.db import tables
from app.schemas import drive
from app.schemas.drive import DriveFolderList, DriveId, DriveLinkView, DriveMountRequest

VALID_ID = "1AbC-dEf_0123456789"


@pytest.mark.parametrize(
    ("value", "accepted"),
    [
        pytest.param(VALID_ID, True, id="valide"),
        pytest.param("1AbCdEfGh", False, id="trop_court"),
        pytest.param("1AbCdEfGhIjK/../files", False, id="barre"),
        pytest.param("1AbC.dEfGhIjKlMn", False, id="point"),
        pytest.param("1AbCdEfGhIjK?alt=media", False, id="point_d_interrogation"),
        pytest.param("javascript:1AbCdEfGhIjK", False, id="deux_points"),
        pytest.param(
            f"https://drive.google.com/drive/folders/{VALID_ID}", False, id="adresse_complete"
        ),
        pytest.param("a" * 128, True, id="128_caracteres"),
        pytest.param("a" * 129, False, id="trop_long"),
        pytest.param(f"{VALID_ID}\n", False, id="fin_de_ligne"),
        pytest.param(f"{VALID_ID}' or '1'='1", False, id="apostrophe"),
    ],
)
def test_drive_id_pattern(value: str, accepted: bool) -> None:
    adapter: TypeAdapter[str] = TypeAdapter(DriveId)
    if accepted:
        assert adapter.validate_python(value) == value
        assert DriveMountRequest(folder_id=value).folder_id == value
    else:
        with pytest.raises(ValidationError):
            adapter.validate_python(value)
        with pytest.raises(ValidationError):
            DriveMountRequest(folder_id=value)


def test_drive_id_pattern_is_the_one_of_the_database() -> None:
    assert TypeAdapter(DriveId).json_schema()["pattern"] == tables.DRIVE_ID_PATTERN


def test_mount_request_forbids_extra() -> None:
    body: dict[str, Any] = {"folder_id": VALID_ID, "holder_user_id": str(uuid4())}
    with pytest.raises(ValidationError, match="extra_forbidden"):
        DriveMountRequest.model_validate(body)
    with pytest.raises(ValidationError, match="folder_id"):
        DriveMountRequest.model_validate({})


def test_link_view_has_file_id_only_when_available() -> None:
    """AC-48: an identifier is given if and only if the person may open the file."""
    link = DriveLinkView(status="available", file_id=VALID_ID)
    assert link.model_dump() == {"status": "available", "file_id": VALID_ID}
    for status in ("access_removed", "document_deleted"):
        refused = DriveLinkView.model_validate({"status": status, "file_id": None})
        assert refused.file_id is None
        with pytest.raises(ValidationError):
            DriveLinkView.model_validate({"status": status, "file_id": VALID_ID})
    with pytest.raises(ValidationError):
        DriveLinkView(status="available", file_id=None)
    with pytest.raises(ValidationError):
        DriveLinkView(status="available", file_id="not a drive id")


def test_folder_list_is_bounded() -> None:
    folder = {"id": VALID_ID, "name": "Contrats partagés", "kind": "folder"}
    assert len(DriveFolderList.model_validate({"folders": [folder] * 1_000}).folders) == 1_000
    with pytest.raises(ValidationError):
        DriveFolderList.model_validate({"folders": [folder] * 1_001})


def test_closed_lists_match_the_plan() -> None:
    """The lists of the plan, copied, and their mirrors in the database."""
    assert get_args(drive.DriveConnectionState) == (
        "connected",
        "reconnect_required",
        "not_connected",
    )
    assert get_args(drive.DriveMountStatus) == ("syncing", "up_to_date", "delayed", "suspended")
    assert get_args(drive.DriveSuspensionReason) == (
        "holder_connection_unusable",
        "holder_not_editor",
        "holder_left_organization",
        "holder_lost_folder_access",
    )
    assert get_args(drive.DriveLimit) == ("files", "depth")
    assert get_args(drive.DriveSkipReason) == (
        "unsupported_format",
        "file_type_mismatch",
        "file_too_large",
        "export_failed",
    )
    assert get_args(drive.DriveNotice) == (
        "drive_not_connected",
        "drive_reconnect_required",
        "drive_unreachable",
        "drive_unavailable",
        "drive_not_permitted",
    )
    # The values of `?drive=` after `/drive/callback` (plan « Contrat API »).
    assert get_args(drive.DriveCallbackResult) == (
        "connected",
        "denied",
        "partial",
        "wrong_account",
        "blocked",
        "expired",
        "error",
    )
    assert get_args(drive.DriveFolderLocation) == (
        "my_drive",
        "shared_with_me",
        "shared_drives",
        "folder",
    )
    assert get_args(drive.DriveSyncRequestStatus) == ("requested", "already_pending")

    assert set(get_args(drive.DriveConnectionState)) == {
        *tables.DRIVE_CONNECTION_STATUS_VALUES,
        "not_connected",
    }
    assert get_args(drive.DriveSuspensionReason) == tables.DRIVE_SUSPENSION_REASON_VALUES
    assert get_args(drive.DriveLimit) == tables.DRIVE_LIMIT_VALUES
    assert get_args(drive.DriveSkipReason) == tables.DRIVE_SKIP_REASON_VALUES
