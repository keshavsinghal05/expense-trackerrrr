import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config  # noqa: F401  (loads .env before DATABASE_URL is read)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATABASE_URL = f"sqlite:///{BASE_DIR / 'expenses.db'}"


def normalize_database_url(url: str) -> str:
    """
    Hosting providers (Render, Neon, Heroku...) often give URLs starting with
    "postgres://", which SQLAlchemy no longer accepts. Convert to the
    psycopg2 driver form "postgresql+psycopg2://".
    """
    url = url.strip()
    if url.startswith("postgres://"):
        url = "postgresql+psycopg2://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


DATABASE_URL = normalize_database_url(os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL)
IS_SQLITE = DATABASE_URL.startswith("sqlite")

engine_kwargs = {}

if IS_SQLITE:
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    # Cloud databases close idle connections; pre_ping reconnects transparently.
    engine_kwargs["pool_pre_ping"] = True
    engine_kwargs["pool_recycle"] = 300

if config.IS_PRODUCTION and IS_SQLITE:
    config.logger.warning(
        "Running in production with SQLite. Render's disk is temporary, so ALL users and "
        "expenses will be lost on restart/redeploy. Set DATABASE_URL to a PostgreSQL database."
    )

engine = create_engine(DATABASE_URL, **engine_kwargs)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
