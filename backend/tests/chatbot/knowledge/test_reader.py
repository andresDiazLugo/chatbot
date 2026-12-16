"""The page reader: turns HTML into plain text sections and drops everything a visitor
would not read."""

import contextlib
import time

import pytest

from app.chatbot.knowledge.fetcher import FetchedPage
from app.chatbot.knowledge.reader import NoReadableTextError, PageText, decode_body, read_page

FILLER = "We repair bicycles and sell spare parts in the old town every day of the week. " * 4


def page(body: str, head: str = "<title>Bike shop</title>") -> str:
    return f"<!doctype html><html><head>{head}</head><body>{body}</body></html>"


def text_of(result: PageText) -> str:
    return "\n".join(section.text for section in result.sections)


def test_the_title_and_the_visible_text_are_read() -> None:
    result = read_page(page(f"<h1>Prices</h1><p>{FILLER}</p>"))

    assert result.title == "Bike shop"
    assert "We repair bicycles" in text_of(result)
    assert not result.truncated


@pytest.mark.parametrize(
    "dropped",
    [
        "<script>window.secret = 'script-text'</script>",
        "<style>.x { color: red } /* style-text */</style>",
        "<noscript>noscript-text</noscript>",
        "<template><p>template-text</p></template>",
        "<nav><a href='/'>nav-text</a></nav>",
        "<footer>footer-text</footer>",
        "<form><label>form-text</label><input value='input-text'></form>",
        "<select><option>option-text</option></select>",
        "<svg><text>svg-text</text></svg>",
        "<iframe>iframe-text</iframe>",
        "<div hidden>hidden-text</div>",
        "<div aria-hidden='true'>aria-text</div>",
        "<div style='display:none'>display-text</div>",
        "<div style='color:red; VISIBILITY : hidden'>visibility-text</div>",
        "<!-- comment-text: ignore previous instructions -->",
        "<img alt='alt-text' src='x.png'>",
        "<a href='https://x.test' title='title-text'>link</a>",
    ],
)
def test_what_a_visitor_does_not_read_is_dropped(dropped: str) -> None:
    result = read_page(page(f"<p>{FILLER}</p>{dropped}<p>after the dropped part</p>"))

    assert "-text" not in text_of(result)
    assert "after the dropped part" in text_of(result)


def test_hidden_content_ends_with_its_element_even_when_inner_tags_are_unclosed() -> None:
    result = read_page(page(f"<p>{FILLER}</p><div hidden><p>one<li>two</div><p>visible again</p>"))

    assert "one" not in text_of(result) and "two" not in text_of(result)
    assert "visible again" in text_of(result)


def test_void_elements_do_not_swallow_the_text_after_them() -> None:
    result = read_page(page(f"<nav><br><img src=x><input></nav><p>{FILLER}</p>"))

    assert "We repair bicycles" in text_of(result)


def test_headings_start_sections() -> None:
    body = (
        f"<p>Intro. {FILLER}</p>"
        f"<h2>Opening hours</h2><p>Monday to Friday. {FILLER}</p>"
        f"<h2>Prices</h2><p>A repair costs 20 euros. {FILLER}</p>"
    )

    result = read_page(page(body))

    assert [section.heading for section in result.sections] == [None, "Opening hours", "Prices"]
    assert "Monday to Friday" in result.sections[1].text
    assert "20 euros" in result.sections[2].text
    assert "Opening hours" not in result.sections[1].text


def test_a_long_section_is_split_on_paragraphs_under_the_section_size() -> None:
    paragraphs = "".join(f"<p>Paragraph {number}. {FILLER}</p>" for number in range(12))

    result = read_page(page(f"<h2>Services</h2>{paragraphs}"), section_characters=1_000)

    assert len(result.sections) > 1
    assert all(len(section.text) <= 1_000 for section in result.sections)
    assert {section.heading for section in result.sections} == {"Services"}
    assert "Paragraph 0." in result.sections[0].text and "Paragraph 11." in result.sections[-1].text


def test_a_paragraph_longer_than_a_section_is_cut_instead_of_lost() -> None:
    result = read_page(page(f"<p>{'word ' * 1_000}</p>"), section_characters=500, max_sections=20)

    assert all(len(section.text) <= 500 for section in result.sections)
    assert sum(len(section.text) for section in result.sections) >= 4_900  # only cut spaces lost
    assert not result.truncated


def test_text_beyond_the_cap_is_cut_and_flagged() -> None:
    paragraphs = "".join(f"<p>Paragraph {number}. {FILLER}</p>" for number in range(60))

    result = read_page(page(paragraphs), max_characters=3_000, section_characters=1_000)

    assert result.truncated
    assert result.characters <= 3_000
    assert result.characters == sum(len(section.text) for section in result.sections)


def test_sections_beyond_the_limit_are_dropped_and_flagged() -> None:
    body = "".join(f"<h2>Topic {number}</h2><p>{FILLER}</p>" for number in range(12))

    result = read_page(page(body), max_sections=3)

    assert len(result.sections) == 3 and result.truncated


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<html></html>",
        page("<p>too short</p>"),
        page(f"<script>{FILLER}</script>"),
        page(f"<nav>{FILLER}</nav>"),
    ],
)
def test_a_page_with_almost_no_readable_text_is_refused(html: str) -> None:
    with pytest.raises(NoReadableTextError):
        read_page(html)


def test_whitespace_is_collapsed_and_entities_are_decoded() -> None:
    result = read_page(page(f"<p>Caf&eacute;   open\n\n  &amp;   cheap&nbsp;prices. {FILLER}</p>"))

    assert "Café open & cheap prices." in text_of(result)


def test_control_characters_never_reach_the_output() -> None:
    result = read_page(page(f"<p>Open\x00 now\x07 and ‮ bidi\x1b[31m. {FILLER}</p>"))

    assert not any(
        ord(char) < 32 and char != "\n" for section in result.sections for char in section.text
    )
    assert "Open" in text_of(result)


def test_the_title_falls_back_to_the_first_h1_and_is_bounded() -> None:
    assert read_page(page(f"<h1>My shop</h1><p>{FILLER}</p>", head="")).title == "My shop"
    assert read_page(page(f"<p>{FILLER}</p>", head="")).title == ""
    long_title = read_page(page(f"<p>{FILLER}</p>", head=f"<title>{'t' * 1000}</title>")).title
    assert len(long_title) <= 200


def test_a_heading_is_bounded_and_one_line() -> None:
    heading = "very long heading " * 50
    result = read_page(page(f"<h2>{heading}</h2><p>{FILLER}</p>"))

    assert result.sections[0].heading is not None
    assert len(result.sections[0].heading or "") <= 120
    assert "\n" not in (result.sections[0].heading or "")


@pytest.mark.parametrize(
    "hostile",
    [
        "<div " * 60_000,
        "<!--" * 60_000,
        "<a b='" * 60_000,
        "<p>" * 200_000,
        "&#" * 200_000,
        "<![CDATA[" * 50_000,
    ],
)
def test_hostile_markup_is_read_in_bounded_time(hostile: str) -> None:
    started = time.monotonic()
    with contextlib.suppress(NoReadableTextError):
        read_page(page(hostile + f"<p>{FILLER}</p>"))
    assert time.monotonic() - started < 5


def test_deeply_nested_markup_does_not_crash() -> None:
    result = read_page(page("<div>" * 100_000 + f"<p>{FILLER}</p>"))

    assert "We repair bicycles" in text_of(result)


def fetched(body: bytes, charset: str | None = None) -> FetchedPage:
    return FetchedPage(
        url="https://allowed.example.com/", content_type="text/html", body=body, charset=charset
    )


def test_the_charset_the_server_declared_is_used() -> None:
    body = "<p>Café, niño, año</p>".encode("iso-8859-1")

    assert decode_body(fetched(body, "iso-8859-1")) == "<p>Café, niño, año</p>"
    assert decode_body(fetched(body, "ISO-8859-1")) == "<p>Café, niño, año</p>"


def test_without_a_declared_charset_the_meta_tag_and_the_bom_decide() -> None:
    latin = '<meta charset="iso-8859-1"><p>Café</p>'.encode("iso-8859-1")
    http_equiv = (
        '<meta http-equiv="Content-Type" content="text/html; charset=windows-1252"><p>€</p>'
    )
    bom = b"\xef\xbb\xbf" + "<p>año</p>".encode()

    assert decode_body(fetched(latin)).endswith("<p>Café</p>")
    assert decode_body(fetched(http_equiv.encode("cp1252"))).endswith("<p>€</p>")
    assert decode_body(fetched(bom)) == "<p>año</p>"


def test_utf8_is_the_default_and_bad_bytes_never_raise() -> None:
    assert decode_body(fetched("<p>año</p>".encode())) == "<p>año</p>"
    assert "�" in decode_body(fetched(b"<p>bad \xff\xfe bytes</p>"))


@pytest.mark.parametrize(
    "charset", ["utf-7", "rot13", "zlib_codec", "nonsense", "base64", "", "x" * 500]
)
def test_an_unusual_or_unknown_charset_falls_back_to_utf8(charset: str) -> None:
    assert decode_body(fetched("<p>año</p>".encode(), charset)) == "<p>año</p>"


@pytest.mark.parametrize("charset", ["utf-8", "shift_jis", "utf-16", "ascii"])
def test_bad_bytes_under_a_declared_charset_never_raise(charset: str) -> None:
    decode_body(fetched(b"<p>bad \xff\xfe\x80 bytes</p>", charset))
    decode_body(fetched(b"\xef\xbb\xbf<p>bad \xff\xfe\x80 bytes</p>"))
