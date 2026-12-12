"""
One place that decides "who is making this request?".

Both the website (cookie `access_token`) and the JSON API
(`Authorization: Bearer <token>` header) go through `user_from_token`, so the
rules are always identical:
  * the token must be a valid, unexpired ACCESS token,
  * the user must still exist,
  * the account must be active (not disabled by an admin).

`get_current_admin` adds one more rule: role must be "admin".
The role is read from the database on every request (not from the token), so
disabling or demoting someone takes effect immediately.
"""
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from .auth import verify_token, ADMIN_ACCESS_COOKIE
from .database import get_db
from . import models

# auto_error=False: a missing header is fine, we then fall back to the cookie.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/users/login", auto_error=False)


def token_from_request(request: Request, bearer_token: Optional[str] = None) -> Optional[str]:
    return bearer_token or request.cookies.get("access_token")


def user_from_token(db: Session, token: Optional[str]) -> Optional[models.User]:
    if not token:
        return None

    user_id = verify_token(token)
    if user_id is None:
        return None

    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user or not user.is_active:
        return None

    return user


def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> models.User:

    user = user_from_token(db, token_from_request(request, token))

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def get_current_user_id(user: models.User = Depends(get_current_user)) -> int:
    return user.id


def get_current_admin(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> models.User:
    """
    Admin API access: a Bearer token, or else the separate admin-panel cookie,
    or else the normal site cookie. The role is checked in the database.
    """
    if token:
        candidates = [token]
    else:
        candidates = [request.cookies.get(ADMIN_ACCESS_COOKIE), request.cookies.get("access_token")]

    found_user = None
    for candidate in candidates:
        user = user_from_token(db, candidate)
        if user and user.is_admin:
            return user
        found_user = found_user or user

    if found_user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    raise HTTPException(status_code=403, detail="Administrator access required")
