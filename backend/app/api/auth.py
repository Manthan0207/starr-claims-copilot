from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.security import (
    COOKIE,
    SESSION_SECONDS,
    CurrentUser,
    User,
    check_password,
    client_address,
    create_session,
    hash_password,
)
from app.db import transaction
from app.services import audit

router = APIRouter(prefix="/api/auth", tags=["auth"])

MAX_FAILURES = 10
_NO_USER = hash_password("no such user")


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@router.post("/login")
def login(body: Login, request: Request, response: Response) -> User:
    email = body.email.strip().lower()
    who = f"{email}|{client_address(request)}"[:300]
    with transaction() as db:
        failures = db.execute(
            "select count(*) as n from login_failures where who = %s"
            " and failed_at > now() - interval '15 minutes'",
            (who,),
        ).fetchone()
        row = db.execute("select * from users where email = %s", (email,)).fetchone()
    if failures["n"] >= MAX_FAILURES:
        raise HTTPException(429, "Too many wrong passwords. Please try again in 15 minutes")
    # Unknown emails take the same time as known ones.
    is_correct = check_password(body.password, row["password_hash"] if row else _NO_USER)
    with transaction() as db:
        if row is None or not is_correct:
            db.execute("insert into login_failures (who) values (%s)", (who,))
            db.execute("delete from login_failures where failed_at < now() - interval '1 day'")
        else:
            db.execute("delete from login_failures where who = %s", (who,))
            audit.record(db, "logged_in", claim_id=None, actor=row["email"])
    if row is None or not is_correct:
        raise HTTPException(401, "Wrong email or password")
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(
        COOKIE,
        create_session(str(row["id"])),
        max_age=SESSION_SECONDS,
        httponly=True,
        secure=secure,
        samesite="lax",
    )
    return User(str(row["id"]), row["email"], row["name"], row["role"])


@router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(COOKIE)


@router.get("/me")
def me(user: CurrentUser) -> User:
    return user
