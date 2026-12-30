"""One read of a Google API with the access token of a person's own grant (specs 023 and 029): GET
only, no redirect, a bounded JSON answer. No text, ID, URL nor token is logged or put in an error.
"""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

ReadOutcome = Literal["found", "gone", "refused", "unreachable"]


@dataclass(frozen=True)
class ReadResult[T]:
    outcome: ReadOutcome
    value: T | None = field(default=None, repr=False)
    token_refused: bool = False


def _status(code: int) -> ReadOutcome:
    if code in (404, 410):
        return "gone"
    if code in (401, 403):
        return "refused"
    return "unreachable"


async def read_json(
    http: httpx.AsyncClient,
    token: str,
    url: str,
    params: httpx.QueryParams,
    *,
    seconds: float,
    max_bytes: int,
) -> ReadResult[dict[str, Any]]:
    try:
        async with asyncio.timeout(seconds):
            async with http.stream(
                "GET",
                url,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=seconds,
                follow_redirects=False,
            ) as response:
                if response.status_code != 200:
                    return ReadResult(
                        _status(response.status_code), token_refused=response.status_code == 401
                    )
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65_536):
                    if len(body) + len(chunk) > max_bytes:
                        return ReadResult("unreachable")
                    body.extend(chunk)
                data = json.loads(body)
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
        return ReadResult("unreachable")
    if not isinstance(data, dict):
        return ReadResult("unreachable")
    return ReadResult("found", data)
