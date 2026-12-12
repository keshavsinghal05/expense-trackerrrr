from bash import models
from bash.database import SessionLocal

from conftest import make_user, add_expense, login


def test_wrong_password_is_rejected():
    """Regression test for the missing `return` in /ui/login."""
    make_user("alice", "password123")
    client, r = login("alice", "WRONG-password")
    assert r.status_code == 401
    assert "Invalid credentials" in r.text
    assert "access_token" not in client.cookies


def test_unknown_user_is_rejected_without_crash():
    client, r = login("nobody", "whatever123")
    assert r.status_code == 401


def test_register_then_login_and_dashboard(anon):
    r = anon.post("/ui/register", data={
        "username": "bob", "email": "Bob@Example.com",
        "password": "password123", "confirm_password": "password123",
    })
    assert r.status_code == 200 and "Account created" in r.text

    client, r = login("bob", "password123")
    assert r.status_code == 302 and r.headers["location"] == "/ui/dashboard"
    assert client.get("/ui/dashboard").status_code == 200


def test_registration_cannot_create_admin(anon):
    anon.post("/ui/register", data={
        "username": "mallory", "email": "m@example.com",
        "password": "password123", "confirm_password": "password123",
        "role": "admin", "is_active": "true",
    })
    with SessionLocal() as db:
        user = db.query(models.User).filter_by(username="mallory").one()
        assert user.role == models.ROLE_USER


def test_registration_validation(anon):
    r = anon.post("/ui/register", data={
        "username": "shorty", "email": "s@example.com",
        "password": "short", "confirm_password": "short",
    })
    assert r.status_code == 400 and "at least 8" in r.text


def test_disabled_user_cannot_login_and_session_stops():
    uid = make_user("carol")
    client, r = login("carol")
    assert r.status_code == 302
    assert client.get("/ui/dashboard").status_code == 200

    with SessionLocal() as db:
        db.get(models.User, uid).is_active = False
        db.commit()

    # existing cookie no longer works, and refresh doesn't revive it
    r = client.get("/ui/dashboard")
    assert r.status_code in (302, 307) and r.headers["location"] == "/ui/refresh"
    r = client.get("/ui/refresh")
    assert r.headers["location"] == "/ui/login"

    _, r = login("carol")
    assert r.status_code == 403 and "disabled" in r.text


def test_refresh_keeps_session():
    make_user("dave")
    client, _ = login("dave")
    del client.cookies["access_token"]
    r = client.get("/ui/refresh")
    assert r.status_code == 302 and r.headers["location"] == "/ui/dashboard"
    assert client.get("/ui/dashboard").status_code == 200


def test_api_bearer_login_and_ownership(anon):
    a = make_user("alice")
    b = make_user("bob")
    b_expense = add_expense(b, 50)

    r = anon.post("/users/login", data={"username": "alice", "password": "password123"})
    assert r.status_code == 200
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    assert anon.get("/users/me", headers=headers).json()["username"] == "alice"
    assert "password" not in anon.get("/users/me", headers=headers).json()

    # alice can't delete bob's expense
    assert anon.delete(f"/expenses/{b_expense}", headers=headers).status_code == 403
    # alice only sees her own
    add_expense(a, 5)
    mine = anon.get("/expenses/me", headers=headers).json()
    assert len(mine) == 1 and mine[0]["amount"] == 5


def test_api_rejects_invalid_expense(anon):
    make_user("alice")
    token = anon.post("/users/login", data={"username": "alice", "password": "password123"}).json()["access_token"]
    r = anon.post("/expenses/", json={"amount": -5, "category": "Food", "description": "", "expense_date": "2026-01-01"},
                  headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 422


def test_refresh_token_is_not_accepted_as_access_token(anon):
    make_user("alice")
    tokens = anon.post("/users/login", data={"username": "alice", "password": "password123"}).json()
    r = anon.get("/users/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"})
    assert r.status_code == 401


def test_ui_add_expense_validation():
    make_user("alice")
    client, _ = login("alice")
    r = client.post("/ui/add-expense", data={"amount": "-3", "category": "Food",
                                             "description": "x", "expense_date": "2026-01-01"})
    assert r.status_code == 400
    r = client.post("/ui/add-expense", data={"amount": "3", "category": "Food",
                                             "description": "x", "expense_date": "2026-01-01"})
    assert r.status_code == 302
