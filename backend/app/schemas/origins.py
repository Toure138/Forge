"""Where a file of a discussion comes from, when it is not its person's own: a public source (spec
051), a database of the organization (spec 052) or the person's Drive (spec 053). Written by Forge,
kept in `documents.origin`."""

from typing import Annotated, Final

from pydantic import Field, TypeAdapter

from app.schemas.data_sources import DataOrigin
from app.schemas.drive import DriveOrigin
from app.schemas.public_data import PublicOrigin

Origin = Annotated[PublicOrigin | DataOrigin | DriveOrigin, Field(discriminator="source")]
ORIGIN: Final[TypeAdapter[PublicOrigin | DataOrigin | DriveOrigin]] = TypeAdapter(Origin)
