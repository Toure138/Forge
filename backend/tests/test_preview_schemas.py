"""The contract of the previews (spec 028, plan « Contrat API »; AC-8, AC-16)."""

from typing import Any
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.answer_blocks import AnswerBlock, AnswerBlocks, GalleryBlock, GalleryItem
from app.schemas.previews import AttachmentPreview, PreviewRef, SourcePreview

BLOCKS: TypeAdapter[Any] = TypeAdapter(AnswerBlocks)


def ref(side: int = 320) -> PreviewRef:
    return PreviewRef(id=uuid4(), width=side, height=1)


def gallery(count: int = 1, **changes: Any) -> dict[str, Any]:
    items = [GalleryItem(n=n + 1, image=ref()).model_dump(mode="json") for n in range(count)]
    return {"version": 1, "id": "gallery", "kind": "gallery", "items": items, "more": 0} | changes


def chart(line: int) -> AnswerBlock:
    return AnswerBlock(
        id=f"table-{line}", state="impossible", line=line, rows=1, columns=2, charts=[],
        not_found=[1],
    )  # fmt: skip


def test_an_image_exactly_when_available() -> None:
    SourcePreview(status="available", page=3, label="page", image=ref(1_600))
    SourcePreview(status="unavailable", page=3, label="image", image=None)
    for changes in (
        {"image": None},
        {"status": "unavailable"},
        {"page": 0},
        {"label": "Rapport"},
    ):
        with pytest.raises(ValidationError):
            SourcePreview.model_validate(
                {"status": "available", "page": 3, "label": "page", "image": ref()} | changes
            )


def test_a_preview_has_a_size_and_a_thumbnail_is_small() -> None:
    for width in (0, 1_601):
        with pytest.raises(ValidationError):
            ref(width)
    AttachmentPreview(thumbnail=ref(), page=ref(1_600))
    with pytest.raises(ValidationError):
        AttachmentPreview(thumbnail=ref(321), page=ref(1_600))
    with pytest.raises(ValidationError):
        GalleryItem(n=1, image=ref(321))


def test_a_gallery_holds_numbers_and_ids_only() -> None:
    assert len(GalleryBlock.model_validate(gallery(8, more=2)).items) == 8
    for refused in (
        gallery(0),
        gallery(9),
        gallery(more=-1),
        gallery(name="plan-étage.png"),
        gallery(url="/api/previews/x"),
        gallery(items=[gallery()["items"][0] | {"text": "x"}]),
        gallery(items=[gallery()["items"][0]] * 2),
    ):
        with pytest.raises(ValidationError):
            GalleryBlock.model_validate(refused)


def test_one_gallery_after_the_charts() -> None:
    charts = [chart(line).model_dump(mode="json") for line in range(1, 12)]
    accepted = BLOCKS.validate_python([*charts[:10], gallery()])
    assert [block.kind for block in accepted] == ["chart"] * 10 + ["gallery"]
    assert BLOCKS.validate_python([gallery()])
    for refused in (charts, [*charts, gallery()], [gallery(), charts[0]], [gallery(), gallery()]):
        with pytest.raises(ValidationError):
            BLOCKS.validate_python(refused)
