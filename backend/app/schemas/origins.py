"""Where a file of a discussion comes from, when it is not its person's own: a public source (spec
051) or a database of the organization (spec 052). Written by Forge, kept in `documents.origin`."""

from typing import Annotated, Final

from pydantic import Field, TypeAdapter

from app.schemas.data_sources import DataOrigin
from app.schemas.public_data import PublicOrigin

Origin = Annotated[PublicOrigin | DataOrigin, Field(discriminator="source")]
ORIGIN: Final[TypeAdapter[PublicOrigin | DataOrigin]] = TypeAdapter(Origin)
