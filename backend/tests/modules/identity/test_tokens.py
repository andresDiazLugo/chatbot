import hashlib
import re

import pytest

from app.modules.identity.tokens import IssuedToken, hash_token, issue_token


@pytest.mark.parametrize("prefix", ["mhs_", "mht_"])
def test_issued_token_has_prefix_and_its_hash_matches(prefix: str) -> None:
    issued = issue_token(prefix)  # type: ignore[arg-type]

    assert isinstance(issued, IssuedToken)
    assert issued.plain.startswith(prefix)
    assert len(issued.plain) > len(prefix) + 32
    assert issued.hashed == hashlib.sha256(issued.plain.encode()).hexdigest()
    assert issued.hashed == hash_token(issued.plain)
    assert len(issued.hashed) == 64
    assert issued.plain not in issued.hashed


def test_two_issued_tokens_differ() -> None:
    first = issue_token("mhs_")
    second = issue_token("mhs_")

    assert first.plain != second.plain
    assert first.hashed != second.hashed


@pytest.mark.parametrize("prefix", ["mhs_", "mht_"])
def test_token_body_is_43_urlsafe_characters(prefix: str) -> None:
    issued = issue_token(prefix)  # type: ignore[arg-type]

    assert re.fullmatch(re.escape(prefix) + r"[A-Za-z0-9_-]{43}", issued.plain)


def test_repr_and_str_never_show_the_plain_token() -> None:
    issued = issue_token("mhs_")

    assert issued.plain not in repr(issued)
    assert issued.plain not in str(issued)
    assert issued.hashed in repr(issued)
    plain, hashed = issued
    assert (plain, hashed) == (issued.plain, issued.hashed)
