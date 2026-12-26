from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import (
    check_login_rate_limit,
    clear_failed_logins,
    clear_session_cookie,
    get_current_user,
    hash_password,
    public_user,
    record_failed_login,
    set_session_cookie,
    verify_password,
)
from app.database.session import get_db
from app.models import User

router = APIRouter()


class LoginRequest(BaseModel):
    username: str
    password: str


class InitialSetupRequest(BaseModel):
    username: str = Field(
        min_length=3,
        max_length=50,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,49}$",
    )
    password: str = Field(min_length=12, max_length=256)
    display_name: str | None = Field(default=None, max_length=100)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=256)


@router.get("/setup-status")
def setup_status(db: Session = Depends(get_db)):
    configured_user = (
        db.query(User.id)
        .filter(User.is_active.is_(True), User.password_hash.isnot(None))
        .first()
    )
    return {"setup_required": configured_user is None}


@router.post("/setup", status_code=201)
def initial_setup(
    payload: InitialSetupRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    configured_user = (
        db.query(User.id)
        .filter(User.is_active.is_(True), User.password_hash.isnot(None))
        .first()
    )
    if configured_user is not None:
        raise HTTPException(
            status_code=409,
            detail="Initial setup has already been completed. Sign in instead.",
        )

    username = payload.username.strip()
    display_name = (payload.display_name or payload.username).strip()
    user = db.query(User).filter_by(username=username).first()
    if user is None:
        user = User(
            username=username,
            display_name=display_name,
            role="admin",
            is_active=True,
            password_hash=hash_password(payload.password),
        )
        db.add(user)
    else:
        # Upgrade a legacy placeholder user row instead of leaving it unable
        # to authenticate while also preventing setup from creating duplicates.
        user.display_name = display_name
        user.role = "admin"
        user.is_active = True
        user.password_hash = hash_password(payload.password)
    try:
        db.commit()
        db.refresh(user)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Initial account creation could not be completed. Refresh and sign in.",
        )

    request.state.auth_user_id = user.id
    request.state.auth_username = user.username
    set_session_cookie(request, response, user)
    return {"user": public_user(user)}


@router.post("/login")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    check_login_rate_limit(request)
    user = db.query(User).filter_by(username=payload.username.strip()).first()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        record_failed_login(request)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID or password.",
        )

    clear_failed_logins(request)
    request.state.auth_user_id = user.id
    request.state.auth_username = user.username
    set_session_cookie(request, response, user)
    return {"user": public_user(user)}


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(401, "Current password is incorrect.")
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    set_session_cookie(request, response, user)
    return {"message": "Password updated successfully.", "user": public_user(user)}


@router.get("/me")
def current_user(user: User = Depends(get_current_user)):
    return {"user": public_user(user)}


@router.post("/logout")
def logout(
    response: Response,
    user: User = Depends(get_current_user),
):
    clear_session_cookie(response)
    return {"message": "Signed out."}
