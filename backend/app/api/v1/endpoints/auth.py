from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import (
    clear_session_cookie,
    get_current_user,
    public_user,
    set_session_cookie,
    verify_password,
)
from app.database.session import get_db
from app.models import User

router = APIRouter()


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    user = db.query(User).filter_by(username=payload.username.strip()).first()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID or password.",
        )

    request.state.auth_user_id = user.id
    request.state.auth_username = user.username
    set_session_cookie(request, response, user)
    return {"user": public_user(user)}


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
