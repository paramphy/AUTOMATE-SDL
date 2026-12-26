"""Local single-user authentication for the AUTOMATE SDL Control Center."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import DATA_DIR
from app.database.session import SessionLocal, get_db
from app.models import User

COOKIE_NAME = "sdl_session"
SESSION_TTL_SECONDS = 12 * 60 * 60
PBKDF2_ITERATIONS = 310_000
DEFAULT_USERNAME = "SDL"
DEFAULT_PASSWORD = "SDL"
_SECRET_FILE = DATA_DIR / "auth_secret.key"


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _secret_key() -> bytes:
    """Load or create a persistent signing key outside the source repository."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not _SECRET_FILE.exists():
        try:
            descriptor = os.open(
                str(_SECRET_FILE),
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(secrets.token_bytes(48))
                stream.flush()
                os.fsync(stream.fileno())
    secret = _SECRET_FILE.read_bytes()
    if len(secret) < 32:
        raise RuntimeError(f"Authentication signing key is invalid: {_SECRET_FILE}")
    return secret


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return "pbkdf2_sha256$" + str(PBKDF2_ITERATIONS) + "$" + _b64encode(salt) + "$" + _b64encode(digest)


def verify_password(password: str, encoded_hash: str | None) -> bool:
    if not encoded_hash:
        return False
    try:
        algorithm, rounds, salt_text, digest_text = encoded_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        expected = _b64decode(digest_text)
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            _b64decode(salt_text),
            int(rounds),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def ensure_default_user() -> None:
    """Create the requested local SDL account without resetting an existing password."""
    db = SessionLocal()
    try:
        user = db.query(User).filter_by(username=DEFAULT_USERNAME).first()
        if user is None:
            user = User(
                username=DEFAULT_USERNAME,
                display_name="SDL local user",
                role="admin",
                is_active=True,
                password_hash=hash_password(DEFAULT_PASSWORD),
            )
            db.add(user)
        elif not user.password_hash:
            # One-time migration for the existing placeholder user record.
            user.password_hash = hash_password(DEFAULT_PASSWORD)
        db.commit()
    finally:
        db.close()


def create_session_token(user: User) -> str:
    payload = {
        "sub": user.id,
        "username": user.username,
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }
    encoded = _b64encode(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    )
    signature = hmac.new(
        _secret_key(), encoded.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{encoded}.{_b64encode(signature)}"


def _decode_session_token(token: str) -> dict | None:
    try:
        encoded, supplied_signature = token.split(".", 1)
        expected_signature = hmac.new(
            _secret_key(), encoded.encode("ascii"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(_b64decode(supplied_signature), expected_signature):
            return None
        payload = json.loads(_b64decode(encoded))
        if int(payload.get("exp", 0)) <= int(time.time()):
            return None
        if not isinstance(payload.get("sub"), int):
            return None
        return payload
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def set_session_cookie(request: Request, response, user: User) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=create_session_token(user),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/api/v1",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/api/v1",
        httponly=True,
        samesite="lax",
    )


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    token = request.cookies.get(COOKIE_NAME)
    payload = _decode_session_token(token) if token else None
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    user = db.query(User).filter_by(id=payload["sub"], username=payload.get("username")).first()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is no longer valid.",
        )

    # The audit middleware reads these scalar values after endpoint dependencies finish.
    request.state.auth_user_id = user.id
    request.state.auth_username = user.username
    return user


def public_user(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name or user.username,
        "role": user.role,
    }
