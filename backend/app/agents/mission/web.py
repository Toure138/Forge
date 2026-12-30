"""The web in a Mission (spec 037, plan P2 and P4; FR-1, FR-2, FR-5 to FR-8; ADR-0029).

« Chercher sur le web » sends its own instructions, word for word. « Lire une page » opens the pages
that the engine gave, in its order, or the addresses that the person wrote. No model chooses one: a
choice made after reading a private document would tell something of it.

What leaves was approved with the plan, or carries the label of all that was read before it was
written (`Work.label`). `cleared` then holds it back: public, it leaves; private, the person is
shown exactly these texts; confidential, never.
"""

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from itertools import zip_longest
from types import MappingProxyType
from typing import Final

from app.agents.blocks.search import Found, FoundDocument
from app.agents.capabilities.labels import may_leave
from app.agents.capabilities.registry import WEB_READ, WEB_SEARCH
from app.agents.mission.context import Executing, Handed, Proposed, SendingNotAgreed
from app.agents.mission.tasks import RUNNERS, Outcome, Runner, Work
from app.services.web_access import WEB_BASE, characters_of
from app.web.errors import WebError
from app.web.session import WebPage, WebSession


def _web(context: Executing) -> WebSession:
    if context.web is None:
        raise WebError("not_available")
    return context.web


async def cleared(work: Work, proposed: Proposed) -> tuple[str, ...]:
    """What may leave of these exact texts, as the person may have corrected them, or
    `SendingNotAgreed`: the Mission goes on without the web."""
    if may_leave(work.label, agreed=False):
        return proposed.texts
    web = _web(work.context)
    if may_leave(await work.label_now(), agreed=True):
        web.sent.asked += 1
        answer = await work.context.agree(proposed)
        if answer is not None and may_leave(await work.label_now(), agreed=True):
            return answer
    web.sent.refused += 1
    raise SendingNotAgreed


async def web_search(work: Work) -> Outcome:
    web, words = _web(work.context), work.task.instructions
    if not web.searched(words):
        (words,) = await cleared(work, Proposed("search", (words,)))
    async with work.places:
        links = await WEB_SEARCH.run(web, words)
    return Outcome(Handed("public", links=tuple(links)))


async def web_read(work: Work) -> Outcome:
    """The first pages that can be read, as many as asked. A page that cannot is replaced by the
    next one, unless the person was shown the addresses: they agreed to those only."""
    web, asked = _web(work.context), work.documents
    if asked < (work.task.max_documents or 0):
        work.on_limits(["documents"])
    links = [[link.address for link in handed.links] for _, handed in work.given]
    left = list(dict.fromkeys([*work.task.addresses, *_in_turn(links)]))
    if work.added:  # a revision wants other pages than those already read
        left = [address for address in left if not web.opened(address)]
    pages: dict[object, WebPage] = {}
    failure: WebError | None = None

    async def open_one(address: str) -> WebPage | WebError:
        async with work.places:
            await work.context.meter.check()
            try:
                page: WebPage = await WEB_READ.run(web, address)
                return page
            except WebError as error:
                return error

    while left and len(pages) < asked:
        together, left = left[: asked - len(pages)], left[asked - len(pages) :]
        allowed = await cleared(work, Proposed("pages", tuple(together)))
        for found in await asyncio.gather(*map(open_one, allowed)):
            if isinstance(found, WebError):
                failure = found
            else:
                pages.setdefault(found.id, found)
        work.on_read(len(pages), asked)
        if not may_leave(work.label, agreed=False):
            break
    if not pages:
        raise failure or WebError("unreadable")
    documents = [
        FoundDocument(page.id, WEB_BASE, characters_of(page), ()) for page in pages.values()
    ]
    return Outcome(Handed("public", found=Found(tuple(documents))))


def _in_turn(searches: Iterable[Sequence[str]]) -> list[str]:
    """The best of each search first, then the second ones…, each address once."""
    rows = zip_longest(*searches)
    return list(dict.fromkeys(one for row in rows for one in row if one is not None))


ALL_RUNNERS: Final[Mapping[str, Runner]] = MappingProxyType(
    {**RUNNERS, WEB_SEARCH.name: web_search, WEB_READ.name: web_read}
)
