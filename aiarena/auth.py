import hashlib
import secrets
from threading import BoundedSemaphore
from typing import Annotated
from uuid import UUID

import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr

from aiarena.arena.contracts import Input
from aiarena.config import settings
from aiarena.db import connect
from aiarena.rate import limit

router = APIRouter(prefix="/api/auth")
COOKIE = "aiarena_session"
hasher = PasswordHasher()
hash_slots = BoundedSemaphore(2)
dummy_hash = hasher.hash(secrets.token_urlsafe(32))


class Credentials(Input):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,28}$")
    password: SecretStr = Field(min_length=12, max_length=128)


class Account(BaseModel):
    id: UUID
    username: str
    is_admin: bool = False


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def require_account(request: Request) -> Account:
    token = request.cookies.get(COOKIE)
    if not token or len(token) != 43:
        raise HTTPException(401, "Sign in to continue")
    with connect() as db:
        row = db.execute(
            """SELECT a.id, a.username, a.is_admin FROM sessions s
               JOIN accounts a ON a.id = s.account_id
               WHERE s.token_digest = %s AND s.expires_at > now()""",
            (digest(token),),
        ).fetchone()
    if row is None:
        raise HTTPException(401, "Session expired")
    limit(f"api:{row['id']}", 120, 2)
    return Account(**row)


User = Annotated[Account, Depends(require_account)]


def require_admin(user: User, request: Request) -> Account:
    if not user.is_admin:
        raise HTTPException(403, "Administrator access required")
    if not settings().secure_cookies and request.url.hostname not in (
        "localhost",
        "127.0.0.1",
        "::1",
    ):
        raise HTTPException(403, "Use a local address or HTTPS with secure cookies")
    return user


Admin = Annotated[Account, Depends(require_admin)]


def issue_session(db, account: Account, response: Response) -> Account:
    token = secrets.token_urlsafe(32)
    cfg = settings()
    db.execute(
        """INSERT INTO sessions VALUES (%s, %s, now() + make_interval(secs => %s))""",
        (digest(token), account.id, cfg.session_seconds),
    )
    response.set_cookie(
        COOKIE,
        token,
        max_age=cfg.session_seconds,
        httponly=True,
        secure=cfg.secure_cookies,
        samesite="strict",
        path="/api",
    )
    return account


def auth_limits(request: Request, username: str) -> None:
    ip = request.client.host if request.client else "unknown"
    limit(f"auth:{ip}", 15, 0.2)
    limit(f"auth-name:{username}", 8, 0.1)


@router.post("/register", status_code=201)
def register(data: Credentials, request: Request, response: Response) -> Account:
    username = data.username.lower()
    auth_limits(request, username)
    with hash_slots:
        password_hash = hasher.hash(data.password.get_secret_value())
    try:
        with connect() as db:
            row = db.execute(
                """INSERT INTO accounts (username, password_hash) VALUES (%s, %s)
                   RETURNING id, username""",
                (username, password_hash),
            ).fetchone()
            return issue_session(db, Account(**row), response)
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "Username unavailable") from None


@router.post("/login")
def login(data: Credentials, request: Request, response: Response) -> Account:
    username = data.username.lower()
    auth_limits(request, username)
    with connect() as db:
        row = db.execute(
            "SELECT id, username, password_hash, is_admin FROM accounts WHERE username = %s",
            (username,),
        ).fetchone()
    encoded = row["password_hash"] if row else dummy_hash
    password = data.password.get_secret_value()
    with hash_slots:
        try:
            valid = hasher.verify(encoded, password)
        except VerificationError, InvalidHashError:
            valid = False
        if not valid or row is None:
            raise HTTPException(401, "Invalid username or password")
        replacement = hasher.hash(password) if hasher.check_needs_rehash(encoded) else None
    with connect() as db:
        # A grant or revocation during the slow hash check requires a new sign-in.
        if not db.execute(
            """SELECT id FROM accounts WHERE id=%s AND is_admin=%s AND password_hash=%s
               FOR UPDATE""",
            (row["id"], row["is_admin"], encoded),
        ).fetchone():
            raise HTTPException(401, "Account changed. Sign in again.")
        if replacement:
            db.execute(
                "UPDATE accounts SET password_hash = %s WHERE id = %s",
                (replacement, row["id"]),
            )
        account = Account(id=row["id"], username=row["username"], is_admin=row["is_admin"])
        return issue_session(db, account, response)


@router.get("/me")
def me(user: User) -> Account:
    return user


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token_digest = %s", (digest(token),))
    response.delete_cookie(
        COOKIE, path="/api", httponly=True, samesite="strict", secure=settings().secure_cookies
    )
