"""The name of a file, from the title that a person gave (spec 036, FR-12)."""

import re
from typing import Final

from app.result_files.content import seen

MAX_LENGTH: Final = 120
_FORBIDDEN: Final = re.compile(r'[\\/:*?"<>|\x00-\x1f\u200c-\u200f]+')
# Windows keeps these for its devices, whatever comes after the dot.
_RESERVED: Final = re.compile(r"(?i)(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?:\..*)?")
_DEFAULT: Final = "Résultat"


def file_name(title: str, extension: str) -> str:
    """`title` without what a system forbids, nor a dot that hides or changes the kind of file."""
    name = " ".join(_FORBIDDEN.sub(" ", seen(title)).split())
    name = name[:MAX_LENGTH].strip(". ")
    if not name:
        name = _DEFAULT
    if _RESERVED.fullmatch(name):
        name = f"{_DEFAULT} {name}"
    return f"{name}.{extension}"
