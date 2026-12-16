"""Turn a page's HTML into the text a visitor would read, split into sections.

Only text nodes are kept. Scripts, styles, navigation, footers, forms, hidden elements,
comments and attribute values (``alt``, ``title``, ...) never reach the model: they are what a
visitor does not read, and the easiest place to hide instructions. Parsing uses the standard
library, and every step is linear in the size of the page, which the fetcher already bounds.
"""

import re
from html.parser import HTMLParser

from app.chatbot.knowledge.fetcher import FetchedPage
from app.shared.contracts import Contract
from app.shared.errors import AppError

MIN_READABLE_CHARACTERS = 200
MAX_TITLE_CHARACTERS = 200
MAX_HEADING_CHARACTERS = 120

_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param"}
    | {"source", "track", "wbr"}
)
_DROPPED = frozenset(
    {"script", "style", "noscript", "template", "svg", "math", "iframe", "object", "canvas"}
    | {"nav", "footer", "form", "select", "textarea", "button", "datalist", "dialog"}
)
_HEADINGS = frozenset({"h1", "h2", "h3", "h4"})
_BLOCKS = frozenset(
    {"p", "div", "li", "ul", "ol", "tr", "table", "section", "article", "main", "header"}
    | {"aside", "blockquote", "pre", "dl", "dt", "dd", "figure", "figcaption", "address"}
    | {"h5", "h6", "details", "summary", "body", "br", "hr", "fieldset"}
)
_HIDDEN_STYLE = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.IGNORECASE)
# Control characters, bidi overrides and lone surrogates: nothing a person reads, and a NUL
# would be refused by the database.
_UNREADABLE = re.compile("[\x00-\x1f\x7f-\x9f‎‏‪-‮⁦-⁩﻿\ud800-\udfff]")


class Section(Contract):
    heading: str | None
    text: str


class PageText(Contract):
    title: str
    sections: tuple[Section, ...]
    characters: int
    truncated: bool


class NoReadableTextError(AppError):
    code = "no_readable_text"


# Only encodings a web page really uses: ``codecs`` also knows transforms such as rot13 or utf-7
# that no browser honors and that could hide markup from a person reading the source.
_KNOWN_CHARSET = re.compile(
    r"(?:utf-?8|utf-?16(?:le|be)?|us-ascii|ascii|latin-?1|iso-?8859-\d{1,2}|windows-?125\d"
    r"|koi8-[ru]|shift_jis|euc-jp|euc-kr|gb2312|gbk|gb18030|big5)",
    re.IGNORECASE,
)
_META_CHARSET = re.compile(
    rb"<meta[^>]{0,300}?charset\s*=\s*[\"']?([A-Za-z0-9._:-]{1,40})", re.IGNORECASE
)


def decode_body(page: FetchedPage) -> str:
    """The page as text: the charset the server declared, else a byte-order mark, else the
    ``<meta>`` tag in the first 2 KiB, else UTF-8. Bad bytes become U+FFFD, never an error."""
    body = page.body
    candidates: list[str] = []
    if page.charset:
        candidates.append(page.charset)
    if body.startswith(b"\xef\xbb\xbf"):
        candidates.append("utf-8-sig")
    elif body.startswith((b"\xff\xfe", b"\xfe\xff")):
        candidates.append("utf-16")
    meta = _META_CHARSET.search(body[:2048])
    if meta:
        candidates.append(meta.group(1).decode("ascii"))
    for name in candidates:
        if name == "utf-8-sig" or name == "utf-16" or _KNOWN_CHARSET.fullmatch(name):
            try:
                return body.decode(name, errors="replace")
            except LookupError:
                continue
    return body.decode("utf-8", errors="replace")


def _clean(text: str) -> str:
    return " ".join(_UNREADABLE.sub(" ", text).split())


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[tuple[str, str]] = []  # ("h" | "p", text), in page order
        self.title_parts: list[str] = []
        self.first_h1 = ""
        self._stack: list[tuple[str, bool]] = []  # (tag, hides its content)
        self._open: dict[str, int] = {}  # how many of each tag are open, to ignore stray ends
        self._hidden = 0
        self._in_title = False
        self._paragraph: list[str] = []
        self._heading: list[str] | None = None
        self._heading_tag = ""

    def _flush(self) -> None:
        text = _clean(" ".join(self._paragraph))
        self._paragraph = []
        if text:
            self.items.append(("p", text))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID:
            if tag in _BLOCKS and not self._hidden:
                self._flush()
            return
        names = {name for name, _ in attrs}
        values = dict(attrs)
        hides = (
            tag in _DROPPED
            or "hidden" in names
            or (values.get("aria-hidden") or "").strip().lower() == "true"
            or bool(_HIDDEN_STYLE.search(values.get("style") or ""))
        )
        self._stack.append((tag, hides))
        self._open[tag] = self._open.get(tag, 0) + 1
        if hides:
            self._hidden += 1
        if self._hidden:
            return
        if tag == "title":
            self._in_title = True
        elif tag in _HEADINGS and self._heading is None:
            self._flush()
            self._heading, self._heading_tag = [], tag
        elif tag in _BLOCKS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID or not self._open.get(tag):
            return
        while True:
            name, hides = self._stack.pop()
            self._open[name] -= 1
            if hides:
                self._hidden -= 1
            if not self._hidden:
                self._close(name)
            if name == tag:
                return

    def _close(self, name: str) -> None:
        if name == "title":
            self._in_title = False
        elif name == self._heading_tag and self._heading is not None:
            text = _clean(" ".join(self._heading))[:MAX_HEADING_CHARACTERS].rstrip()
            self._heading, self._heading_tag = None, ""
            if text:
                self.items.append(("h", text))
                if name == "h1" and not self.first_h1:
                    self.first_h1 = text
        elif name in _BLOCKS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        elif self._hidden:
            return
        elif self._heading is not None:
            self._heading.append(data)
        else:
            self._paragraph.append(data)

    def finish(self) -> None:
        self.close()
        self._flush()


def _cut(text: str, limit: int) -> list[str]:
    """``text`` in pieces of at most ``limit`` characters, cut at spaces when possible."""
    pieces: list[str] = []
    while len(text) > limit:
        cut = text.rfind(" ", 0, limit + 1)
        if cut <= limit // 2:
            cut = limit
        pieces.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        pieces.append(text)
    return pieces


def _pack(paragraphs: list[str], limit: int) -> list[str]:
    """Paragraphs joined into blocks of at most ``limit`` characters."""
    blocks: list[str] = []
    current: list[str] = []
    size = 0
    for paragraph in paragraphs:
        for piece in _cut(paragraph, limit):
            if current and size + 1 + len(piece) > limit:
                blocks.append("\n".join(current))
                current, size = [], 0
            size += len(piece) + (1 if current else 0)
            current.append(piece)
    if current:
        blocks.append("\n".join(current))
    return blocks


def read_page(
    html: str,
    *,
    max_characters: int = 48_000,
    section_characters: int = 6_000,
    max_sections: int = 8,
) -> PageText:
    """The readable text of ``html`` in at most ``max_sections`` sections of at most
    ``section_characters`` and ``max_characters`` in all; ``truncated`` says something was left
    out. Raises ``NoReadableTextError`` when there is too little to analyze."""
    reader = _Reader()
    reader.feed(html)
    reader.finish()

    grouped: list[tuple[str | None, list[str]]] = [(None, [])]
    for kind, text in reader.items:
        if kind == "h":
            grouped.append((text, []))
        else:
            grouped[-1][1].append(text)

    readable = sum(len(text) for _, paragraphs in grouped for text in paragraphs)
    if readable < MIN_READABLE_CHARACTERS:
        raise NoReadableTextError("The page has too little readable text to analyze")

    sections: list[Section] = []
    characters = 0
    truncated = False
    for heading, paragraphs in grouped:
        for block in _pack(paragraphs, section_characters):
            remaining = max_characters - characters
            if len(sections) >= max_sections or remaining <= 0:
                truncated = True
                break
            if len(block) > remaining:
                block, truncated = _cut(block, remaining)[0], True
            sections.append(Section(heading=heading, text=block))
            characters += len(block)
        if truncated:
            break

    title = _clean(" ".join(reader.title_parts)) or reader.first_h1
    return PageText(
        title=title[:MAX_TITLE_CHARACTERS].rstrip(),
        sections=tuple(sections),
        characters=characters,
        truncated=truncated,
    )
