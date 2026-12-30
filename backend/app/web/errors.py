"""Why the web gave nothing (spec 037): closed words, never an address nor a text."""

from typing import Literal

WebErrorKind = Literal[
    "not_available",  # no engine
    "closed",  # the organization or the person may not use it any more
    "site_refused",  # by the lists of the organization
    "unknown_address",  # neither found by the engine here, nor written by the person
    "too_many",  # searches or pages
    "too_costly",
    "not_public",
    "unreachable",
    "timeout",
    "refused",  # by the site: robots, sign-in, payment, another site
    "too_large",
    "unreadable",
]


class WebError(Exception):
    def __init__(self, kind: WebErrorKind) -> None:
        super().__init__(kind)
        self.kind = kind
