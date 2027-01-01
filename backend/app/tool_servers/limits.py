"""Server-controlled bounds for external tools (spec 024 P9)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ToolLimits:
    max_servers: int = 10
    max_open_tools: int = 20
    max_tools: int = 100
    max_pages: int = 10
    max_name_chars: int = 60
    max_description_chars: int = 4000
    max_schema_chars: int = 20000
    max_open_chars: int = 100_000
    """Of the open tools of a server together: what bounds the cost of a message (spec 057)."""
    max_calls: int = 10
    list_timeout: float = 10
    call_timeout: float = 30
    max_response_bytes: int = 2 * 1024 * 1024
    max_argument_chars: int = 10000
    max_result_chars: int = 20000
    confirmation_seconds: int = 3600
