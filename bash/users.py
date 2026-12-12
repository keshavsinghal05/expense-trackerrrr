from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from . import auth, models, schemas
from .database import get_db
from .dependencies import get_current_user

router = APIRouter(tags=["Users"])


@router.get("/users-test")
def users_test():
    return {"message": "Users router working"}


# API LOGIN (used by /docs "Authorize" button and any API client).
# The website itself logs in through /ui/login with cookies.
@router.post("/users/login", response_model=schemas.Token)
def api_login(
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    user = db.query(models.User).filter(models.User.username == form.username).first()

    if not user:
        auth.dummy_verify()
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not auth.verify_password(form.password, user.password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account disabled")

    return schemas.Token(
        access_token=auth.create_access_token({"user_id": user.id}),
        refresh_token=auth.create_refresh_token({"user_id": user.id}),
    )


@router.get("/users/me", response_model=schemas.UserResponse)
def read_me(user: models.User = Depends(get_current_user)):
    return user
