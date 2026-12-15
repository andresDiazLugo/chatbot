import pytest
from argon2 import PasswordHasher

from app.modules.identity import passwords
from app.modules.identity.passwords import (
    WeakPasswordError,
    hash_password,
    needs_rehash,
    validate_password,
    verify_dummy,
    verify_password,
)
from app.shared.errors import AppError

TOO_SHORT = "Password must be at least 12 characters"
TOO_LONG = "Password must be at most 128 characters"
HAS_EMAIL = "Password must not contain your email"
TOO_COMMON = "Password is too common"
COMMON_ENTRY = "startfinding"  # 12 chars, listed in data/common_passwords.txt


def test_weak_password_error_is_an_app_error_with_its_code() -> None:
    assert issubclass(WeakPasswordError, AppError)
    assert WeakPasswordError.code == "weak_password"


def test_rejects_11_chars_accepts_12() -> None:
    with pytest.raises(WeakPasswordError) as info:
        validate_password("a1b2c3d4e5f", None)
    assert info.value.message == TOO_SHORT
    assert info.value.code == "weak_password"

    assert validate_password("a1b2c3d4e5fg", None) == "a1b2c3d4e5fg"


def test_counts_length_after_nfkc() -> None:
    # "\ufb01" (one character) normalizes to "fi" (two characters).
    accepted = "\ufb01" + "q7w8e9r0t1"  # 11 characters before NFKC, 12 after
    assert len(accepted) == 11
    assert validate_password(accepted, None) == "fi" + "q7w8e9r0t1"

    rejected = "\ufb01" + "q7w8e9r0t"  # 10 characters before, 11 after
    with pytest.raises(WeakPasswordError) as info:
        validate_password(rejected, None)
    assert info.value.message == TOO_SHORT

    too_long = "\ufb01" * 65  # 65 characters before, 130 after
    with pytest.raises(WeakPasswordError) as info:
        validate_password(too_long, None)
    assert info.value.message == TOO_LONG


def test_rejects_129_chars_accepts_128() -> None:
    assert validate_password("aB3$" * 32, None) == "aB3$" * 32

    with pytest.raises(WeakPasswordError) as info:
        validate_password("aB3$" * 32 + "x", None)
    assert info.value.message == TOO_LONG


def test_rejects_email_and_local_part() -> None:
    email = "ana.perez@mail.com"
    for password in ("xxana.perez@mail.comxx", "xxana.perezxx", "XXANA.PEREZXX"):
        with pytest.raises(WeakPasswordError) as info:
            validate_password(password, email)
        assert info.value.message == HAS_EMAIL

    assert validate_password("xxana.perezxx", None) == "xxana.perezxx"
    assert validate_password("xxanaperezxx", email) == "xxanaperezxx"


def test_rejects_common_password_case_insensitively() -> None:
    for password in (COMMON_ENTRY, COMMON_ENTRY.upper(), COMMON_ENTRY.capitalize()):
        with pytest.raises(WeakPasswordError) as info:
            validate_password(password, None)
        assert info.value.message == TOO_COMMON


def test_error_messages_never_include_the_password() -> None:
    secret = "Zq9-unique-secret"
    for candidate, email in ((secret + "x" * 120, None), ("short", None), (secret, secret)):
        with pytest.raises(WeakPasswordError) as info:
            validate_password(candidate, email)
        assert info.value.message in {TOO_SHORT, TOO_LONG, HAS_EMAIL, TOO_COMMON}
        assert secret not in str(info.value)


def test_hash_verifies_and_wrong_password_does_not() -> None:
    password_hash = hash_password("correct horse battery")

    assert verify_password(password_hash, "correct horse battery") is True
    assert verify_password(password_hash, "wrong horse battery") is False
    assert needs_rehash(password_hash) is False


def test_verify_password_on_mismatch_returns_false_and_does_not_raise() -> None:
    password_hash = hash_password("correct horse battery")

    result = verify_password(password_hash, "another password")

    assert result is False


def test_needs_rehash_detects_outdated_parameters() -> None:
    old = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash("correct horse battery")

    assert needs_rehash(old) is True


def test_hash_is_argon2id() -> None:
    assert hash_password("x" * 12).startswith("$argon2id$")


def test_verify_dummy_runs_a_real_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []
    original = PasswordHasher.verify

    def spy(self: PasswordHasher, hash: str | bytes, password: str | bytes) -> bool:
        calls.append((str(hash), str(password)))
        return original(self, hash, password)

    monkeypatch.setattr(PasswordHasher, "verify", spy)

    verify_dummy("some password attempt")
    assert len(calls) == 1
    assert calls[0][0].startswith("$argon2id$")


def test_common_passwords_are_loaded_once_as_lowercase_frozenset() -> None:
    assert isinstance(passwords.COMMON_PASSWORDS, frozenset)
    assert COMMON_ENTRY in passwords.COMMON_PASSWORDS
    assert len(passwords.COMMON_PASSWORDS) > 9000
    assert all(entry == entry.lower() for entry in passwords.COMMON_PASSWORDS)


def test_every_shipped_common_password_is_12_to_128_characters() -> None:
    assert all(12 <= len(entry) <= 128 for entry in passwords.COMMON_PASSWORDS)


def test_email_rule_contains_full_email_or_long_local_part() -> None:
    assert validate_password("correcthorsebattery", "a@x.com") == "correcthorsebattery"

    with pytest.raises(WeakPasswordError) as info:
        validate_password("xxA@X.COMxxxxx", "a@x.com")
    assert info.value.message == HAS_EMAIL

    # 3-char local part is too short to reject on its own.
    assert validate_password("bananarama12345", "ana@x.com") == "bananarama12345"

    # 4-char local part rejects.
    with pytest.raises(WeakPasswordError) as info:
        validate_password("xxanapxxxxxxxx", "anap@x.com")
    assert info.value.message == HAS_EMAIL


@pytest.mark.parametrize(
    "bad_hash",
    [
        "",
        "garbage",
        "$argon2id$v=19$m=65536,t=3,p=4$abc$def",
        "$2b$12$abcdefghijklmnopqrstuu",
        "$argon2id$ñ",
    ],
)
def test_verify_password_returns_false_on_invalid_hash(bad_hash: str) -> None:
    assert verify_password(bad_hash, "correct horse battery") is False


def test_dummy_hash_is_current_argon2id() -> None:
    assert passwords._DUMMY_HASH.startswith("$argon2id$")
    assert needs_rehash(passwords._DUMMY_HASH) is False
