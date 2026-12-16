"""HTTP layer of authentication: cookies, CSRF, client IP, identical answers, no secrets."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import create_app
from app.modules.identity.models import AuthEvent
from app.shared.database import get_session, get_session_factory
from app.shared.mail import get_mailer
from tests.fakes.mailer import FakeMailer

pytestmark = pytest.mark.integration

ORIGIN = "http://localhost:5173"
PASSWORD = "correct horse battery staple 42"
NEW_PASSWORD = "another long passphrase 77 here"


@pytest.fixture
def mailer() -> FakeMailer:
    return FakeMailer()


@pytest.fixture
async def client(db_session: AsyncSession, mailer: FakeMailer) -> AsyncIterator[AsyncClient]:
    app = create_app()

    async def _session() -> AsyncIterator[AsyncSession]:
        yield db_session

    @asynccontextmanager
    async def _background_session() -> AsyncIterator[AsyncSession]:
        yield db_session  # the rolled-back test transaction, not a second connection

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_mailer] = lambda: mailer
    app.dependency_overrides[get_session_factory] = lambda: _background_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as test_client:
        yield test_client


def _email() -> str:
    return f"ana-{uuid4().hex[:12]}@mail.com"


async def _register(client: AsyncClient, email: str, password: str = PASSWORD) -> Any:
    return await client.post(
        "/auth/register", json={"email": email, "password": password, "display_name": "Ana"}
    )


async def _verified(client: AsyncClient, mailer: FakeMailer, email: str) -> None:
    assert (await _register(client, email)).status_code == 202
    response = await client.post("/auth/verify-email", json={"token": mailer.last_token()})
    assert response.status_code == 204


async def _login(
    client: AsyncClient, email: str, password: str = PASSWORD, kind: str = "web"
) -> Any:
    return await client.post(
        "/auth/login", json={"email": email, "password": password, "client": kind}
    )


# ------------------------------------------------------------------------- flows


async def test_full_web_flow_register_verify_login_me_logout(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)

    login = await _login(client, email)
    assert login.status_code == 200
    assert login.json()["user"]["email"] == email

    me = await client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == email

    out = await client.post("/auth/logout", headers={"Origin": ORIGIN})
    assert out.status_code == 204
    assert "mh_session=" in out.headers["set-cookie"]  # cleared
    client.cookies.clear()
    assert (await client.get("/auth/me")).status_code == 401


async def test_me_without_credentials_is_401_with_the_error_body(client: AsyncClient) -> None:
    response = await client.get("/auth/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"
    assert set(response.json()["error"]) == {"code", "message"}


async def test_verify_email_with_a_bad_token_is_400(client: AsyncClient) -> None:
    response = await client.post("/auth/verify-email", json={"token": "mht_nope"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_or_expired_token"


async def test_register_with_a_weak_password_is_422_with_the_error_body(
    client: AsyncClient,
) -> None:
    response = await _register(client, _email(), "short")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "weak_password"


async def test_register_known_and_unknown_email_get_identical_responses(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    known = _email()
    await _verified(client, mailer, known)

    again = await _register(client, known)
    fresh = await _register(client, _email())

    assert (again.status_code, again.json()) == (fresh.status_code, fresh.json())
    assert fresh.status_code == 202
    assert fresh.json() == {"status": "check_your_email"}


async def test_forgot_known_and_unknown_email_get_identical_responses(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    known = _email()
    await _verified(client, mailer, known)

    yes = await client.post("/auth/password/forgot", json={"email": known})
    no = await client.post("/auth/password/forgot", json={"email": _email()})

    assert (yes.status_code, yes.json()) == (no.status_code, no.json())
    assert yes.status_code == 202


async def test_login_wrong_password_and_unknown_email_get_identical_responses(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    known = _email()
    await _verified(client, mailer, known)

    wrong = await _login(client, known, "not the password at all")
    unknown = await _login(client, _email(), "not the password at all")

    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "invalid_credentials"


async def test_login_with_an_unverified_email_is_403(client: AsyncClient) -> None:
    email = _email()
    await _register(client, email)

    response = await _login(client, email)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "email_not_verified"


async def test_emails_are_sent_after_the_response_and_a_failure_changes_nothing(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    mailer.fail = True

    response = await _register(client, _email())

    assert response.status_code == 202  # the answer does not depend on the mail server
    assert mailer.sent == []


# ----------------------------------------------------------------------- cookies


async def test_web_login_sets_cookie_flags_and_no_token_in_body(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)

    response = await _login(client, email)

    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith("mh_session=mhs_")
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie
    assert "max-age=5184000" in cookie
    assert "secure" not in cookie
    assert "domain" not in cookie
    assert "mhs_" not in response.text
    assert set(response.json()) == {"user"}


async def test_mobile_login_returns_token_and_bearer_works(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)

    response = await _login(client, email, kind="mobile")

    assert response.status_code == 200
    assert "set-cookie" not in response.headers
    body = response.json()
    assert body["token"].startswith("mhs_")
    assert body["expires_at"]
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == email


# -------------------------------------------------------------------------- CSRF


async def test_cookie_post_from_foreign_origin_is_403(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    await _login(client, email)

    response = await client.post("/auth/logout", headers={"Origin": "http://evil.example"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "origin_not_allowed"
    assert (await client.get("/auth/me")).status_code == 200  # still logged in


async def test_cookie_post_without_origin_or_referer_is_403(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    await _login(client, email)

    response = await client.post("/auth/logout")

    assert response.status_code == 403


async def test_cookie_post_falls_back_to_the_referer(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    await _login(client, email)

    response = await client.post("/auth/logout", headers={"Referer": f"{ORIGIN}/panel?x=1"})

    assert response.status_code == 204


async def test_bearer_post_without_origin_is_allowed(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    token = (await _login(client, email, kind="mobile")).json()["token"]

    response = await client.post("/auth/logout", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 204


async def test_cookie_and_bearer_mismatch_is_rejected(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    await _login(client, email)  # cookie in the jar
    other = (await _login(client, email, kind="mobile")).json()["token"]

    response = await client.get("/auth/me", headers={"Authorization": f"Bearer {other}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


async def test_throttled_login_answers_429_with_retry_after(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    for _ in range(5):
        assert (await _login(client, email, "wrong password here")).status_code == 401

    response = await _login(client, email, PASSWORD)  # right password, but blocked

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "too_many_attempts"
    assert int(response.headers["retry-after"]) > 0


# ---------------------------------------------------------------------- sessions


async def test_sessions_list_marks_current_and_never_shows_hashes(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    await _login(client, email)
    await _login(client, email, kind="mobile")

    response = await client.get("/auth/sessions")

    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 2
    assert [row["current"] for row in rows].count(True) == 1
    assert "token" not in response.text and "hash" not in response.text


async def test_delete_guessed_or_foreign_session_id_is_404(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    mine, theirs = _email(), _email()
    await _verified(client, mailer, theirs)
    their_token = (await _login(client, theirs, kind="mobile")).json()["token"]
    their_id = (
        await client.get("/auth/sessions", headers={"Authorization": f"Bearer {their_token}"})
    ).json()[0]["id"]
    await _verified(client, mailer, mine)
    await _login(client, mine)

    foreign = await client.delete(f"/auth/sessions/{their_id}", headers={"Origin": ORIGIN})
    guessed = await client.delete(f"/auth/sessions/{uuid4()}", headers={"Origin": ORIGIN})

    assert foreign.status_code == guessed.status_code == 404
    assert foreign.json() == guessed.json()
    assert foreign.json()["error"]["code"] == "session_not_found"


async def test_revoke_own_session_and_revoke_others(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    await _login(client, email)
    mobile = (await _login(client, email, kind="mobile")).json()["token"]

    revoked = await client.post("/auth/sessions/revoke-others", headers={"Origin": ORIGIN})

    assert revoked.status_code == 200
    assert revoked.json() == {"revoked": 1}
    gone = await client.get("/auth/me", headers={"Authorization": f"Bearer {mobile}"})
    assert gone.status_code == 401
    assert (await client.get("/auth/me")).status_code == 200


# -------------------------------------------------------------------- passwords


async def test_reset_clears_the_cookie_and_revokes_sessions(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    await _login(client, email)
    await client.post("/auth/password/forgot", json={"email": email})

    response = await client.post(
        "/auth/password/reset", json={"token": mailer.last_token(), "new_password": NEW_PASSWORD}
    )

    assert response.status_code == 204
    assert "mh_session=" in response.headers["set-cookie"]
    client.cookies.clear()
    assert (await _login(client, email, PASSWORD)).status_code == 401
    assert (await _login(client, email, NEW_PASSWORD)).status_code == 200


async def test_change_password_keeps_this_session_and_needs_the_current_one(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    await _login(client, email)
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}

    wrong = await client.post(
        "/auth/password/change",
        json={**body, "current_password": "not the current one"},
        headers={"Origin": ORIGIN},
    )
    changed = await client.post("/auth/password/change", json=body, headers={"Origin": ORIGIN})

    assert wrong.status_code == 401
    assert changed.status_code == 204
    assert (await client.get("/auth/me")).status_code == 200


# --------------------------------------------------------------- client IP, CORS


async def test_cors_allows_configured_origin_with_credentials(client: AsyncClient) -> None:
    allowed = await client.options(
        "/auth/login",
        headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST"},
    )
    foreign = await client.options(
        "/auth/login",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    plain = await client.get("/health/live", headers={"Origin": ORIGIN})

    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert "access-control-allow-origin" not in foreign.headers
    assert "x-request-id" in plain.headers["access-control-expose-headers"].lower()


# ------------------------------------------------------------------ no secrets


async def test_no_password_or_token_in_logs(
    client: AsyncClient,
    mailer: FakeMailer,
    db_session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    email = _email()
    secrets = [PASSWORD, NEW_PASSWORD]
    await _register(client, email)
    secrets.append(mailer.last_token())
    await client.post("/auth/verify-email", json={"token": mailer.last_token()})
    secrets.append((await _login(client, email, kind="mobile")).json()["token"])
    await _login(client, email)
    await client.post("/auth/password/forgot", json={"email": email})
    secrets.append(mailer.last_token())
    await client.post(
        "/auth/password/reset", json={"token": mailer.last_token(), "new_password": NEW_PASSWORD}
    )

    events = " ".join(str(row) for row in (await db_session.execute(select(AuthEvent.data))).all())
    for secret in secrets:
        assert secret not in caplog.text
        assert secret not in events


# ------------------------------------------------------------- malformed input


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/auth/register", {"email": "a\x00b@mail.com", "password": PASSWORD, "display_name": "A"}),
        ("/auth/register", {"email": "a@mail.com", "password": PASSWORD, "display_name": "A\x00"}),
        ("/auth/login", {"email": "a\x00@mail.com", "password": PASSWORD, "client": "web"}),
        ("/auth/password/forgot", {"email": "a\x00@mail.com"}),
    ],
)
async def test_a_nul_byte_in_a_text_field_is_a_422_not_a_500(
    client: AsyncClient, path: str, body: dict[str, str]
) -> None:
    response = await client.post(path, json=body)

    assert response.status_code == 422


async def test_a_lone_surrogate_escape_in_json_is_a_422_not_a_500(client: AsyncClient) -> None:
    raw = b'{"email": "a\\udcff@mail.com", "password": "x", "client": "web"}'  # \udcff, as sent

    response = await client.post(
        "/auth/login", content=raw, headers={"content-type": "application/json"}
    )

    assert response.status_code == 422


async def test_validation_errors_do_not_echo_what_the_client_sent(client: AsyncClient) -> None:
    secret = "my own secret passphrase 123"

    response = await client.post("/auth/login", json={"password": secret, "client": "web"})

    assert response.status_code == 422
    assert secret not in response.text
    assert {"type", "loc", "msg"} == set(response.json()["detail"][0])


async def test_origin_with_extra_slashes_is_not_allowed(
    client: AsyncClient, mailer: FakeMailer
) -> None:
    email = _email()
    await _verified(client, mailer, email)
    await _login(client, email)

    response = await client.post("/auth/logout", headers={"Origin": f"{ORIGIN}//"})

    assert response.status_code == 403
