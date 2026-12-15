import hashlib
from datetime import timedelta

import pytest

from app.config import Settings
from app.modules.identity.throttle import ThrottlePolicy, policies, throttle_key

HOUR = timedelta(hours=1)


def _settings() -> Settings:
    return Settings(database_url="postgresql+asyncpg://u:p@localhost/db")  # type: ignore[arg-type]


def test_default_policies_follow_the_plan() -> None:
    p = policies(_settings())
    assert p["login-account"].max_failures == 5
    assert p["login-account"].doubling is True
    assert p["login-account"].block == timedelta(minutes=1)
    assert p["login-account"].max_block == HOUR
    assert p["login-account"].window == timedelta(hours=24)
    assert p["login-account"].sliding is True  # 24h after the LAST failure
    assert p["login-account"].until_window_end is False
    assert (p["login-ip"].max_failures, p["login-ip"].window) == (30, timedelta(minutes=15))
    assert p["login-ip"].doubling is False
    assert p["login-ip"].sliding is False
    assert p["login-ip"].until_window_end is False
    assert p["login-ip"].block == timedelta(minutes=15)
    assert p["register-ip"].max_failures == p["forgot-ip"].max_failures == 10
    assert p["forgot-account"].max_failures == 3
    for scope in ("register-ip", "forgot-ip", "forgot-account"):
        assert p[scope].window == HOUR
        assert p[scope].until_window_end is True
        assert p[scope].sliding is False
        assert p[scope].doubling is False


def test_account_key_does_not_contain_the_email() -> None:
    key = throttle_key("login-account", " Ana@Mail.com ")

    assert key == throttle_key("login-account", "ana@mail.com")
    assert "ana" not in key.lower()
    assert "mail.com" not in key
    assert key == "login-account:" + hashlib.sha256(b"ana@mail.com").hexdigest()
    assert throttle_key("forgot-account", "ana@mail.com").startswith("forgot-account:")
    assert throttle_key("login-ip", "10.0.0.1") == "login-ip:10.0.0.1"


def test_per_hour_policy_has_no_block_length() -> None:
    with pytest.raises(ValueError, match="until_window_end"):
        ThrottlePolicy(3, HOUR, timedelta(minutes=5), False, HOUR, until_window_end=True)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"doubling": True},  # doubling a block that lasts to the window end
        {"sliding": True},  # a sliding window has no fixed end
    ],
)
def test_until_window_end_rejects_incompatible_options(kwargs: dict[str, bool]) -> None:
    with pytest.raises(ValueError, match="until_window_end"):
        ThrottlePolicy(
            3,
            HOUR,
            timedelta(0),
            kwargs.get("doubling", False),
            HOUR,
            sliding=kwargs.get("sliding", False),
            until_window_end=True,
        )


def test_a_policy_without_until_window_end_needs_a_positive_block() -> None:
    with pytest.raises(ValueError, match="block"):
        ThrottlePolicy(3, HOUR, timedelta(0), False, HOUR)


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_failures": 0},
        {"window": timedelta(0)},
        {"max_block": timedelta(seconds=30)},  # below block
    ],
)
def test_invalid_numbers_are_rejected(overrides: dict[str, object]) -> None:
    args: dict[str, object] = {
        "max_failures": 5,
        "window": HOUR,
        "block": timedelta(minutes=1),
        "doubling": True,
        "max_block": HOUR,
    }
    with pytest.raises(ValueError, match=r"max_failures|window|max_block"):
        ThrottlePolicy(**{**args, **overrides})  # type: ignore[arg-type]
