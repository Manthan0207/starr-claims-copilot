from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.security import (
    COOKIE,
    SESSION_SECONDS,
    CurrentUser,
    User,
    check_password,
    create_session,
)
from app.db import transaction
from app.services import audit

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@router.post("/login")
def login(body: Login, request: Request, response: Response) -> User:
    with transaction() as db:
        row = db.execute(
            "select * from users where email = %s", (body.email.strip().lower(),)
        ).fetchone()
        if row is None or not check_password(body.password, row["password_hash"]):
            raise HTTPException(401, "Wrong email or password")
        audit.record(db, "logged_in", claim_id=None, actor=row["email"])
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
