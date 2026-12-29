"""Makers of previews for the reading child (spec 028): `scripted(behavior)` is a reader factory
that also replaces `previews.make`, in the child that imports it and nowhere else."""

import contextlib
import os
import socket
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from app.ingestion import previews
from app.ingestion.reader import DocumentReader
from tests.fakes.reader import create_scripted

Behavior = Literal["connects", "crashes", "raises", "never_ends", "not_a_jpeg", "lies"]


def scripted(
    behavior: Behavior, script: Mapping[Any, Any] | None = None, started: Path | None = None
) -> DocumentReader:
    real = previews.make

    def make(*args: Any, **kwargs: Any) -> previews.PreviewManifest:
        out_dir: Path = args[3]
        if started is not None:
            started.touch()
        if behavior == "connects":
            with contextlib.suppress(ConnectionRefusedError):
                socket.create_connection(("127.0.0.1", 9), timeout=1)
        elif behavior == "crashes":
            os._exit(3)
        elif behavior == "raises":
            raise RuntimeError("Rapport visite.pdf")
        elif behavior == "never_ends":
            time.sleep(3600)
        manifest = real(*args, **kwargs)
        if behavior in ("not_a_jpeg", "lies"):
            for path in out_dir.iterdir():
                content = path.read_bytes()
                path.write_bytes(
                    b"<html>" + content[6:] if behavior == "not_a_jpeg" else content + b"\xff\xd9"
                )
        return manifest

    previews.make = make
    return create_scripted(script or {})
