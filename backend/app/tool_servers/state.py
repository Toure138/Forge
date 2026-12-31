"""The state of a tool server, computed and never stored (spec 054, FR-10; ADR-0043): nothing can
stay « connected » because nobody changed it."""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Final

from app.schemas.tool_servers import ToolServerState

PROVEN_FOR: Final = timedelta(days=7)


def state_of(row: Mapping[Any, Any], allowed: Sequence[str], now: datetime) -> ToolServerState:
    if row["disabled"] or row["host"] not in allowed:
        return "disabled"
    if row["test_outcome"] == "unauthorized":
        return "expired"
    tested = row["tested_at"]
    if row["test_outcome"] == "connected" and tested is not None and now - tested < PROVEN_FOR:
        return "connected"
    return "configured"
