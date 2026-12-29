"""What the server says of a preview (spec 028, plan « Contrat API »): its id and its size.

Never an address, a name nor a text: the interface builds the only address (`GET
/api/previews/{id}`), and the rights are read again when it asks for the image.
"""

from typing import Final, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

PAGE_MAX_SIDE = 1_600
THUMBNAIL_MAX_SIDE = 320

PreviewKind = Literal["page", "thumbnail"]
# The media types whose pages are shown (FR-4); an image also has a thumbnail.
IMAGES: Final = frozenset({"png", "jpeg", "tiff"})
ILLUSTRATED: Final = IMAGES | {"pdf"}


class PreviewRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    # Its place is kept on the screen before it arrives (FR-28).
    width: int = Field(ge=1, le=PAGE_MAX_SIDE)
    height: int = Field(ge=1, le=PAGE_MAX_SIDE)

    def is_thumbnail(self) -> bool:
        return max(self.width, self.height) <= THUMBNAIL_MAX_SIDE


class SourcePreview(BaseModel):
    """« Voir la page » above the passage of a source (FR-11, FR-12)."""

    status: Literal["available", "unavailable"]
    page: int = Field(ge=1)
    label: Literal["page", "image"]
    image: PreviewRef | None

    @model_validator(mode="after")
    def _image_only_when_available(self) -> Self:
        if (self.status == "available") != (self.image is not None):
            raise ValueError("image is given for the status 'available', and only for it")
        return self


class AttachmentPreview(BaseModel):
    """An attached image (FR-15): what the list shows, and what « Agrandir » opens."""

    thumbnail: PreviewRef
    page: PreviewRef

    @model_validator(mode="after")
    def _small_thumbnail(self) -> Self:
        if not self.thumbnail.is_thumbnail():
            raise ValueError("this is not a thumbnail")
        return self
