"""
Test setup: every test run uses a brand-new temporary SQLite database, so your
real data (bash/expenses.db or the production database) is never touched.
"""
import os
import tempfile
from pathlib import Path

import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="expense-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP_DIR) / 'test.db'}"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-1234567890"
os.environ["ENVIRONMENT"] = "development"
os.environ.pop("RENDER", None)
os.environ["RESEND_API_KEY"] = ""  # never send real email from tests

from fastapi.testclient import TestClient  # noqa: E402

from bash.main import app  # noqa: E402
from bash.database import Base, engine, SessionLocal  # noqa: E402
from bash import models, auth  # noqa: E402


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


def make_user(username="alice", password="password123", role=models.ROLE_USER, active=True, email=None):
    with SessionLocal() as db:
        user = models.User(
            username=username,
            email=email or f"{username}@example.com",
            password=auth.hash_password(password),
            role=role,
            is_active=active,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user.id


def add_expense(owner_id, amount=10.0, category="Food", description="x", day="2026-01-15"):
    from datetime import date
    with SessionLocal() as db:
        e = models.Expense(owner_id=owner_id, amount=amount, category=category,
                           description=description, expense_date=date.fromisoformat(day))
        db.add(e)
        db.commit()
        return e.id


def login(username="alice", password="password123"):
    """A fresh browser-like client, logged in through the website form."""
    client = TestClient(app, follow_redirects=False)
    r = client.post("/ui/login", data={"username": username, "password": password})
    return client, r


@pytest.fixture
def anon():
    return TestClient(app, follow_redirects=False)
