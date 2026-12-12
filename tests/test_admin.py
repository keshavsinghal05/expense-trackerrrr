from bash import models, auth
from bash.database import SessionLocal

from conftest import make_user, add_expense, login


def admin_client():
    make_user("root", "adminpassword1", role=models.ROLE_ADMIN)
    client, r = login("root", "adminpassword1")
    assert r.headers["location"] == "/admin"
    return client


def csrf(client):
    return auth.csrf_token_for(client.cookies.get("access_token"))


def test_anonymous_redirected_from_admin(anon):
    r = anon.get("/admin")
    assert r.status_code == 302
    assert anon.get("/admin/api/stats").status_code == 401


def test_normal_user_blocked_from_admin():
    make_user("alice")
    client, _ = login("alice")
    for path in ["/admin", "/admin/users", "/admin/expenses", "/admin/reports/pdf"]:
        assert client.get(path).status_code == 403, path
    assert client.get("/admin/api/stats").status_code == 403
    assert client.get("/admin/api/users").status_code == 403
    assert client.post("/admin/users/1/disable", data={"csrf_token": csrf(client)}).status_code == 403


def test_admin_dashboard_and_stats():
    client = admin_client()
    a = make_user("alice")
    make_user("bob", active=False)
    add_expense(a, 10, "Food", day="2026-01-10")
    add_expense(a, 30, "Travel", day="2026-02-10")

    assert client.get("/admin").status_code == 200
    stats = client.get("/admin/api/stats").json()
    assert stats["total_users"] == 3
    assert stats["active_users"] == 2
    assert stats["disabled_users"] == 1
    assert stats["admin_users"] == 1
    assert stats["total_expenses"] == 2
    assert stats["total_spending"] == 40

    monthly = client.get("/admin/api/analytics/monthly").json()
    assert monthly == [{"month": "2026-01", "total": 10, "count": 1},
                       {"month": "2026-02", "total": 30, "count": 1}]
    cats = client.get("/admin/api/analytics/category").json()
    assert cats[0]["category"] == "Travel"


def test_users_search_filter_and_no_password_leak():
    client = admin_client()
    make_user("alice")
    make_user("bob", active=False)

    users = client.get("/admin/api/users", params={"q": "ali"}).json()
    assert [u["username"] for u in users] == ["alice"]
    assert all("password" not in u for u in users)

    disabled = client.get("/admin/api/users", params={"status": "disabled"}).json()
    assert [u["username"] for u in disabled] == ["bob"]

    page = client.get("/admin/users", params={"q": "bob"})
    assert page.status_code == 200 and "bob" in page.text and "$2b$" not in page.text


def test_disable_and_enable_user():
    client = admin_client()
    uid = make_user("alice")

    r = client.post(f"/admin/users/{uid}/disable", data={"csrf_token": csrf(client)})
    assert r.status_code == 303 and "msg=disabled" in r.headers["location"]
    _, r = login("alice")
    assert r.status_code == 403

    client.post(f"/admin/users/{uid}/enable", data={"csrf_token": csrf(client)})
    _, r = login("alice")
    assert r.status_code == 302


def test_csrf_required():
    client = admin_client()
    uid = make_user("alice")
    r = client.post(f"/admin/users/{uid}/disable", data={"csrf_token": "forged"})
    assert "msg=csrf" in r.headers["location"]
    with SessionLocal() as db:
        assert db.get(models.User, uid).is_active


def test_admin_cannot_disable_self():
    client = admin_client()
    with SessionLocal() as db:
        root_id = db.query(models.User).filter_by(username="root").one().id
    r = client.post(f"/admin/users/{root_id}/disable", data={"csrf_token": csrf(client)})
    assert "msg=self" in r.headers["location"]


def test_expense_management_and_pdf():
    client = admin_client()
    a = make_user("alice")
    e1 = add_expense(a, 12, "Food", "lunch")
    add_expense(a, 99, "Rent", "flat", day="2026-03-01")

    page = client.get("/admin/expenses", params={"category": "Food"})
    assert page.status_code == 200 and "lunch" in page.text and "flat" not in page.text

    r = client.post(f"/admin/expenses/{e1}/delete", data={"csrf_token": csrf(client)})
    assert "msg=deleted" in r.headers["location"]
    with SessionLocal() as db:
        assert db.get(models.Expense, e1) is None

    pdf = client.get("/admin/reports/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_demoted_admin_loses_access_immediately():
    client = admin_client()
    with SessionLocal() as db:
        db.query(models.User).filter_by(username="root").one().role = models.ROLE_USER
        db.commit()
    assert client.get("/admin/api/stats").status_code == 403


def test_delete_user_removes_user_and_expenses():
    client = admin_client()
    uid = make_user("alice")
    add_expense(uid, 10)
    add_expense(uid, 20)
    other = make_user("bob")
    keep = add_expense(other, 5)

    page = client.get("/admin/users")
    assert f"/admin/users/{uid}/delete" in page.text

    r = client.post(f"/admin/users/{uid}/delete", data={"csrf_token": csrf(client)})
    assert r.status_code == 303 and "msg=user_deleted" in r.headers["location"]

    with SessionLocal() as db:
        assert db.get(models.User, uid) is None
        assert db.query(models.Expense).filter_by(owner_id=uid).count() == 0
        assert db.get(models.Expense, keep) is not None  # other users untouched
    _, r = login("alice")
    assert r.status_code == 401


def test_delete_user_guards():
    client = admin_client()
    uid = make_user("alice")
    other_admin = make_user("boss", role=models.ROLE_ADMIN)
    with SessionLocal() as db:
        root_id = db.query(models.User).filter_by(username="root").one().id

    # no / wrong CSRF token
    r = client.post(f"/admin/users/{uid}/delete", data={"csrf_token": "forged"})
    assert "msg=csrf" in r.headers["location"]
    # can't delete yourself or another admin
    r = client.post(f"/admin/users/{root_id}/delete", data={"csrf_token": csrf(client)})
    assert "msg=self_delete" in r.headers["location"]
    r = client.post(f"/admin/users/{other_admin}/delete", data={"csrf_token": csrf(client)})
    assert "msg=admin_delete" in r.headers["location"]
    # admins get no delete button
    page = client.get("/admin/users")
    assert f"/admin/users/{other_admin}/delete" not in page.text

    with SessionLocal() as db:
        assert db.get(models.User, uid) is not None
        assert db.get(models.User, other_admin) is not None
        assert db.get(models.User, root_id) is not None


def test_normal_user_cannot_delete_users():
    victim = make_user("victim")
    make_user("alice")
    client, _ = login("alice")
    r = client.post(f"/admin/users/{victim}/delete", data={"csrf_token": csrf(client)})
    assert r.status_code == 403
    with SessionLocal() as db:
        assert db.get(models.User, victim) is not None
