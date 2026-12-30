"""Text of what someone else wrote, for the sources that are not files (specs 023 and 029): HTML
becomes text without resolving links, images or external data."""

from collections.abc import Iterator
from html.parser import HTMLParser
from typing import Final
from uuid import UUID

# The « knowledge base » of the passages that come from no base: an email, an event.
NO_BASE: Final = UUID(int=0)
MAX_PASSAGE_CHARACTERS: Final = 2_000
_IGNORED = frozenset({"script", "style", "head"})
_BLOCKS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "div",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._ignored: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _IGNORED:
            self._ignored.append(tag)
        elif not self._ignored and tag in _BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._ignored:
            if self._ignored[-1] == tag:
                self._ignored.pop()
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignored:
            self.parts.append(data)


def html_text(html: str) -> str:
    parser = _HTMLText()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, AssertionError):
        # A broken HTML declaration cannot turn back into markup or load a resource.
        pass
    return "".join(parser.parts).strip()


def safe_text(value: str) -> str:
    # The provider must receive valid Unicode, even for broken surrogate pairs or NULs.
    return (
        value.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\x00", "\ufffd")
        .encode("utf-8", "replace")
        .decode("utf-8")
    )


def cut(text: str) -> Iterator[str]:
    """Keep every character, preferring paragraph boundaries and cutting long paragraphs."""
    start = 0
    while start < len(text):
        end = min(start + MAX_PASSAGE_CHARACTERS, len(text))
        if end < len(text):
            boundary = text.rfind("\n\n", start, end)
            if boundary > start:
                end = boundary + 2
        yield text[start:end]
        start = end
