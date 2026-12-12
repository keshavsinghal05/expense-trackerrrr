import os

from passlib.context import CryptContext
from jose import JWTError, jwt
from datetime import datetime, timedelta, timezone
from itsdangerous import URLSafeTimedSerializer
from typing import Optional, Dict, Any
import hashlib
import hmac

from .config import SECRET_KEY, COOKIE_SECURE, COOKIE_SAMESITE

# Token settings are configurable via environment variables.
# SECRET_KEY comes from bash/config.py, which refuses an empty key in production.
ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
REFRESH_TOKEN_EXPIRE_MINUTES = int(os.getenv("REFRESH_TOKEN_EXPIRE_MINUTES", "1440"))
REMEMBER_ME_REFRESH_EXPIRE_MINUTES = int(os.getenv("REMEMBER_ME_REFRESH_EXPIRE_MINUTES", str(7 * 24 * 60)))
COOKIE_TOKEN_SALT = os.getenv("COOKIE_TOKEN_SALT", "login")
COOKIE_TOKEN_MAX_AGE = int(os.getenv("COOKIE_TOKEN_MAX_AGE", str(ACCESS_TOKEN_EXPIRE_MINUTES * 60)))

serializer = URLSafeTimedSerializer(SECRET_KEY)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def create_cookie_token(user_id: int) -> str:
    return serializer.dumps(user_id, salt=COOKIE_TOKEN_SALT)


def decode_cookie_token(token: str) -> Optional[int]:
    try:
        return serializer.loads(token, salt=COOKIE_TOKEN_SALT, max_age=COOKIE_TOKEN_MAX_AGE)
    except Exception:
        return None


# PASSWORD HASHING
def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except (ValueError, TypeError):
        # Malformed hash in the database: treat as a failed login, never crash.
        return False


def dummy_verify() -> None:
    """Spend the same time as a real check, so attackers can't tell which usernames exist."""
    pwd_context.dummy_verify()


# CREATE JWT TOKEN
def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_token(data: Dict[str, Any], expires_minutes: int = ACCESS_TOKEN_EXPIRE_MINUTES) -> str:
    to_encode = data.copy()

    expire = _now() + timedelta(minutes=expires_minutes)

    to_encode.update({"exp": expire, "token_type": "access"})

    token = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

    return token


def create_refresh_token(data: Dict[str, Any], expires_minutes: int = REFRESH_TOKEN_EXPIRE_MINUTES) -> str:
    to_encode = data.copy()

    expire = _now() + timedelta(minutes=expires_minutes)

    to_encode.update({"exp": expire, "token_type": "refresh"})

    token = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

    return token


# VERIFY JWT TOKEN
def _decode(token: str, expected_type: str) -> Optional[Dict[str, Any]]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None

    if payload.get("token_type") != expected_type:
        return None

    if not isinstance(payload.get("user_id"), int):
        return None

    return payload


def verify_token(token: str) -> Optional[int]:
    payload = _decode(token, "access")
    return payload["user_id"] if payload else None


def verify_refresh_token(token: str) -> Optional[int]:
    payload = _decode(token, "refresh")
    return payload["user_id"] if payload else None


def refresh_token_is_remember_me(token: str) -> bool:
    payload = _decode(token, "refresh")
    return bool(payload and payload.get("remember"))


# =========================
# COOKIES
# =========================
def set_auth_cookies(response, user_id: int, remember_me: bool = False):
    """Put fresh access + refresh tokens on the response as secure, httpOnly cookies."""
    refresh_minutes = REMEMBER_ME_REFRESH_EXPIRE_MINUTES if remember_me else REFRESH_TOKEN_EXPIRE_MINUTES

    access_token = create_access_token({"user_id": user_id})
    refresh_token = create_refresh_token(
        {"user_id": user_id, "remember": bool(remember_me)},
        expires_minutes=refresh_minutes,
    )

    common = {"httponly": True, "secure": COOKIE_SECURE, "samesite": COOKIE_SAMESITE, "path": "/"}

    response.set_cookie(key="access_token", value=access_token, max_age=COOKIE_TOKEN_MAX_AGE, **common)
    response.set_cookie(key="refresh_token", value=refresh_token, max_age=refresh_minutes * 60, **common)

    return response


def clear_auth_cookies(response):
    for name in ("access_token", "refresh_token"):
        response.delete_cookie(name, path="/", secure=COOKIE_SECURE, httponly=True, samesite=COOKIE_SAMESITE)
    return response


# =========================
# SEPARATE ADMIN SESSION
# =========================
# The admin panel uses its OWN cookies, sent by the browser only to /admin pages.
# So when someone logs in (or out) as a normal user in another tab of the same
# browser, the normal `access_token` cookie changes but the admin session does not:
# the admin tab stays logged in and a refresh shows the new data.
ADMIN_ACCESS_COOKIE = "admin_access_token"
ADMIN_REFRESH_COOKIE = "admin_refresh_token"
ADMIN_COOKIE_PATH = "/admin"


def set_admin_cookies(response, user_id: int, remember_me: bool = False):
    refresh_minutes = REMEMBER_ME_REFRESH_EXPIRE_MINUTES if remember_me else REFRESH_TOKEN_EXPIRE_MINUTES

    access_token = create_access_token({"user_id": user_id})
    refresh_token = create_refresh_token(
        {"user_id": user_id, "remember": bool(remember_me)},
        expires_minutes=refresh_minutes,
    )

    common = {"httponly": True, "secure": COOKIE_SECURE, "samesite": COOKIE_SAMESITE, "path": ADMIN_COOKIE_PATH}

    response.set_cookie(key=ADMIN_ACCESS_COOKIE, value=access_token, max_age=COOKIE_TOKEN_MAX_AGE, **common)
    response.set_cookie(key=ADMIN_REFRESH_COOKIE, value=refresh_token, max_age=refresh_minutes * 60, **common)

    return response


def clear_admin_cookies(response):
    for name in (ADMIN_ACCESS_COOKIE, ADMIN_REFRESH_COOKIE):
        response.delete_cookie(name, path=ADMIN_COOKIE_PATH, secure=COOKIE_SECURE, httponly=True, samesite=COOKIE_SAMESITE)
    return response


# =========================
# CSRF PROTECTION FOR FORMS
# =========================
def csrf_token_for(access_token: Optional[str]) -> str:
    """
    A form token tied to the current login. Another website can't read our
    cookies, so it can't compute this value and can't forge admin form posts.
    """
    if not access_token:
        return ""
    return hmac.new(SECRET_KEY.encode(), f"csrf:{access_token}".encode(), hashlib.sha256).hexdigest()


def csrf_token_valid(access_token: Optional[str], submitted: Optional[str]) -> bool:
    expected = csrf_token_for(access_token)
    return bool(expected) and bool(submitted) and hmac.compare_digest(expected, submitted)
