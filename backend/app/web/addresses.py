"""The addresses that Forge may open (spec 037, plan P1; FR-2, FR-4).

HTTPS on its usual port, a host name and never an IP, no identifier in it. Two addresses are the
same only if they are the same text, once written the way `clean` writes them: one changed by a
single character is another one, that nobody gave.
"""

import ipaddress
import re
from collections.abc import Iterable
from typing import Final
from urllib.parse import urlsplit

import httpx

MAX_ADDRESS: Final = 2_048
MAX_GIVEN: Final = 5  # addresses read in the request of a person
_WRITTEN: Final = re.compile(r"https://[^\s<>\"'`\\]+", re.IGNORECASE)
_AFTER: Final = ".,;:!?\u2026\u00bb\u201d\u2019"
_PAIRS: Final = {")": "(", "]": "[", "}": "{"}


def clean(address: str) -> str | None:
    """`address` as Forge writes it, without its fragment; None: it may not be opened."""
    if len(address) > MAX_ADDRESS or "\\" in address:
        return None
    if any(ord(char) <= 32 or ord(char) == 127 for char in address):
        return None
    try:
        parsed = urlsplit(address)
        if (
            parsed.scheme.lower() != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
        ):
            return None
        url = httpx.URL(address).copy_with(fragment=None)
        host = url.raw_host.decode("ascii")
    except (ValueError, UnicodeError, httpx.InvalidURL):
        return None
    if not re.fullmatch(r"[a-z0-9_-]+(\.[a-z0-9_-]+)+", host) or _is_ip(host):
        return None
    return str(url)


def _is_ip(host: str) -> bool:
    """Also in the forms that some resolvers accept: `127.1`, `0x7f.1`, `017700000001`."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return re.fullmatch(r"(0x[0-9a-f]*|[0-9]+)", host.rpartition(".")[2]) is not None
    return True


def site_of(address: str) -> str:
    """The site of an address that `clean` gave: its host, without `www.`, in ASCII."""
    return httpx.URL(address).raw_host.decode("ascii").removeprefix("www.")


def written_by_a_person(request: str) -> tuple[str, ...]:
    """The addresses that a person wrote in their request, in its order, each once: what the model
    may only name by their number."""
    return tuple(dict.fromkeys(_cleaned(_WRITTEN.findall(request))))[:MAX_GIVEN]


def _cleaned(found: Iterable[str]) -> Iterable[str]:
    for text in found:
        address = clean(_without_punctuation(text))
        if address is not None:
            yield address


def _without_punctuation(text: str) -> str:
    """The sentence goes on after the address: its last points, and a bracket it did not open."""
    while text:
        last = text[-1]
        if last in _AFTER or (last in _PAIRS and text.count(last) > text.count(_PAIRS[last])):
            text = text[:-1]
        else:
            break
    return text
