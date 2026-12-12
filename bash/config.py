"""
Central settings for the app, read from environment variables.

Locally these come from the .env file (loaded below). On Render they come from
the "Environment" tab of the service. Never commit real values to Git.
"""
import logging
import os
import secrets

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("expense_tracker")


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


# Render automatically sets RENDER=true on its servers, so we treat that as
# production even if ENVIRONMENT was not set explicitly.
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
IS_PRODUCTION = ENVIRONMENT == "production" or _env_bool("RENDER", False)


def get_secret_key() -> str:
    """
    Return the key used to sign login tokens.

    Production: SECRET_KEY must be set, otherwise the app refuses to start
    (a guessable key would let anyone forge a login token).
    Development: if missing, a random key is generated for this run only,
    which simply means you get logged out when the server restarts.
    """
    key = os.getenv("SECRET_KEY", "").strip()

    if key:
        if len(key) < 32:
            logger.warning("SECRET_KEY is shorter than 32 characters; use a longer random value.")
        return key

    if IS_PRODUCTION:
        raise RuntimeError(
            "SECRET_KEY environment variable is required in production. "
            "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
        )

    logger.warning("SECRET_KEY not set: using a temporary random key (development only).")
    return secrets.token_urlsafe(48)


SECRET_KEY = get_secret_key()

# Cookies marked "secure" are only sent over HTTPS. Render serves HTTPS, so this is
# on in production and off locally (http://127.0.0.1 would otherwise lose the cookie).
COOKIE_SECURE = _env_bool("COOKIE_SECURE", IS_PRODUCTION)
COOKIE_SAMESITE = os.getenv("COOKIE_SAMESITE", "lax")

# Swagger docs (/docs) are handy locally but are hidden in production unless enabled.
ENABLE_DOCS = _env_bool("ENABLE_DOCS", not IS_PRODUCTION)
