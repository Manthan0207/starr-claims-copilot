"""Passwords, signed sessions and access checks."""

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request

from app.config import get_settings
from app.db import transaction
from app.services.jobs import worker_key

COOKIE = "starr_session"
SESSION_SECONDS = 12 * 3600
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


@dataclass(frozen=True)
class User:
    id: str
    email: str
    name: str
    role: str


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"{salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, digest = stored.split("$")
    found = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **_SCRYPT)
    return hmac.compare_digest(found.hex(), digest)


def _sign(payload: str) -> str:
    key = get_settings().app_secret.get_secret_value().encode()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def create_session(user_id: str) -> str:
    body = json.dumps({"user": user_id, "expires": int(time.time()) + SESSION_SECONDS})
    payload = base64.urlsafe_b64encode(body.encode()).decode()
    return f"{payload}.{_sign(payload)}"


def _read_session(token: str) -> str | None:
    payload, _, signature = token.partition(".")
    if not _same(signature, _sign(payload)):
        return None
    body = json.loads(base64.urlsafe_b64decode(payload))
    return body["user"] if body["expires"] > time.time() else None


def current_user(starr_session: Annotated[str | None, Cookie()] = None) -> User:
    user_id = _read_session(starr_session) if starr_session else None
    row = None
    if user_id:
        with transaction() as db:
            row = db.execute(
                "select id, email, name, role from users where id = %s", (user_id,)
            ).fetchone()
    if row is None:
        raise HTTPException(401, "Please log in")
    return User(str(row["id"]), row["email"], row["name"], row["role"])


def worker_only(
    x_worker_key: Annotated[str | None, Header()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """Allow our own calls and the hosting scheduler."""
    cron_secret = get_settings().cron_secret.get_secret_value()
    is_worker = _same(x_worker_key, worker_key())
    is_scheduler = bool(cron_secret) and _same(authorization, f"Bearer {cron_secret}")
    if not (is_worker or is_scheduler):
        raise HTTPException(403, "Not allowed")


def _same(given: str | None, expected: str) -> bool:
    return hmac.compare_digest((given or "").encode(), expected.encode())


def client_address(request: Request) -> str:
    """The caller's address. The forwarded header is trusted only on Vercel, which sets it."""
    if get_settings().vercel:
        return request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return request.client.host if request.client else ""


CurrentUser = Annotated[User, Depends(current_user)]
