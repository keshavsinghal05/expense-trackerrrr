"""
Admin panel.

HTML pages (logged in via cookie, used from the browser):
    GET  /admin                         dashboard: totals + monthly/category charts
    GET  /admin/users                   user list with search & filters
    POST /admin/users/{id}/disable      disable an account
    POST /admin/users/{id}/enable       re-activate an account
    GET  /admin/expenses                all expenses with search & filters
    POST /admin/expenses/{id}/delete    delete any expense
    GET  /admin/reports/pdf             app-wide PDF report

JSON API (cookie OR "Authorization: Bearer" token):
    GET  /admin/api/stats
    GET  /admin/api/users
    GET  /admin/api/analytics/monthly
    GET  /admin/api/analytics/category

Security rules applied everywhere in this file:
  * every route checks the caller is a logged-in, ACTIVE user with role "admin"
    (re-read from the database each request);
  * every POST form needs a CSRF token tied to the admin's login;
  * roles can NOT be changed from the website (only via bash/create_admin.py),
    so a stolen admin session can't mint new admins;
  * an admin can't disable their own account (avoids locking everyone out);
  * password hashes are never sent to templates or API responses.
"""
from datetime import date, datetime
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlalchemy import extract, func, or_
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from . import auth, models, schemas
from .database import get_db
from .dependencies import get_current_admin, user_from_token
from ui.ui import templates, remove_file
from ui.pdf_reports import generate_admin_pdf

router = APIRouter(prefix="/admin", tags=["Admin"])

USERS_PAGE_SIZE = 20
EXPENSES_PAGE_SIZE = 25

# Flash messages are chosen from this fixed list (by code) so nobody can inject
# arbitrary text into the admin page through the URL.
MESSAGES = {
    "disabled": ("success", "User account disabled."),
    "enabled": ("success", "User account re-activated."),
    "self": ("danger", "You cannot disable your own account."),
    "deleted": ("success", "Expense deleted."),
    "notfound": ("danger", "Item not found."),
    "csrf": ("danger", "Your form expired. Please try again."),
    "user_deleted": ("success", "User and all their expenses were permanently deleted."),
    "self_delete": ("danger", "You cannot delete your own account."),
    "admin_delete": ("danger", "Administrators cannot be deleted from the website. Demote them first with: python -m bash.create_admin demote <username>"),
}


# =========================================================
# ANALYTICS (shared by pages, JSON API and PDF)
# =========================================================
def get_stats(db: Session) -> schemas.AdminStats:
    total_users = db.query(func.count(models.User.id)).scalar() or 0
    active_users = db.query(func.count(models.User.id)).filter(models.User.is_active.is_(True)).scalar() or 0
    admin_users = db.query(func.count(models.User.id)).filter(models.User.role == models.ROLE_ADMIN).scalar() or 0
    total_expenses = db.query(func.count(models.Expense.id)).scalar() or 0
    total_spending = db.query(func.coalesce(func.sum(models.Expense.amount), 0.0)).scalar() or 0.0

    today = date.today()
    this_month = db.query(func.coalesce(func.sum(models.Expense.amount), 0.0)).filter(
        models.Expense.expense_date >= today.replace(day=1),
        models.Expense.expense_date < _next_month(today),
    ).scalar() or 0.0

    return schemas.AdminStats(
        total_users=total_users,
        active_users=active_users,
        disabled_users=total_users - active_users,
        admin_users=admin_users,
        total_expenses=total_expenses,
        total_spending=round(float(total_spending), 2),
        this_month_spending=round(float(this_month), 2),
    )


def _next_month(d: date) -> date:
    return date(d.year + 1, 1, 1) if d.month == 12 else date(d.year, d.month + 1, 1)


def monthly_totals(db: Session) -> list:
    year = extract("year", models.Expense.expense_date)
    month = extract("month", models.Expense.expense_date)
    rows = (
        db.query(year.label("y"), month.label("m"),
                 func.sum(models.Expense.amount), func.count(models.Expense.id))
        .filter(models.Expense.expense_date.isnot(None))
        .group_by(year, month)
        .order_by(year, month)
        .all()
    )
    return [
        {"month": f"{int(y):04d}-{int(m):02d}", "total": round(float(total or 0), 2), "count": int(count)}
        for y, m, total, count in rows
    ]


def category_totals(db: Session) -> list:
    total_col = func.sum(models.Expense.amount)
    rows = (
        db.query(models.Expense.category, total_col, func.count(models.Expense.id))
        .group_by(models.Expense.category)
        .order_by(total_col.desc())
        .all()
    )
    return [
        {"category": cat or "Uncategorized", "total": round(float(total or 0), 2), "count": int(count)}
        for cat, total, count in rows
    ]


def _user_totals_subquery(db: Session):
    return (
        db.query(
            models.Expense.owner_id.label("owner_id"),
            func.count(models.Expense.id).label("expense_count"),
            func.coalesce(func.sum(models.Expense.amount), 0.0).label("total_spent"),
        )
        .group_by(models.Expense.owner_id)
        .subquery()
    )


def top_spenders(db: Session, limit: int = 5) -> list:
    totals = _user_totals_subquery(db)
    rows = (
        db.query(models.User.username, totals.c.expense_count, totals.c.total_spent)
        .join(totals, totals.c.owner_id == models.User.id)
        .order_by(totals.c.total_spent.desc())
        .limit(limit)
        .all()
    )
    return [{"username": u, "count": int(c), "total": round(float(t), 2)} for u, c, t in rows]


def search_users(db: Session, q: str = "", status: str = "all", role: str = "all"):
    totals = _user_totals_subquery(db)
    query = (
        db.query(
            models.User,
            func.coalesce(totals.c.expense_count, 0),
            func.coalesce(totals.c.total_spent, 0.0),
        )
        .outerjoin(totals, totals.c.owner_id == models.User.id)
    )

    q = (q or "").strip()
    if q:
        like = f"%{q}%"
        query = query.filter(or_(models.User.username.ilike(like), models.User.email.ilike(like)))
    if status == "active":
        query = query.filter(models.User.is_active.is_(True))
    elif status == "disabled":
        query = query.filter(models.User.is_active.is_(False))
    if role in (models.ROLE_ADMIN, models.ROLE_USER):
        query = query.filter(models.User.role == role)

    return query.order_by(models.User.id)


def _to_user_admin(user, count, total) -> schemas.UserAdminResponse:
    return schemas.UserAdminResponse(
        id=user.id, username=user.username, email=user.email, role=user.role,
        is_active=bool(user.is_active), created_at=user.created_at,
        expense_count=int(count or 0), total_spent=round(float(total or 0), 2),
    )


def search_expenses(db: Session, q: str = "", category: str = "", username: str = "",
                    date_from: Optional[date] = None, date_to: Optional[date] = None):
    query = db.query(models.Expense, models.User.username).outerjoin(
        models.User, models.User.id == models.Expense.owner_id
    )

    q = (q or "").strip()
    if q:
        like = f"%{q}%"
        query = query.filter(or_(models.Expense.description.ilike(like), models.Expense.category.ilike(like)))
    if category:
        query = query.filter(models.Expense.category == category)
    if username:
        query = query.filter(models.User.username == username.strip())
    if date_from:
        query = query.filter(models.Expense.expense_date >= date_from)
    if date_to:
        query = query.filter(models.Expense.expense_date <= date_to)

    return query.order_by(models.Expense.expense_date.desc(), models.Expense.id.desc())


def _parse_date(value: Optional[str]) -> Optional[date]:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date() if value else None
    except ValueError:
        return None


# =========================================================
# PAGE HELPERS
# =========================================================
def _forbidden() -> HTMLResponse:
    return HTMLResponse(
        "<h3>403 - Administrators only</h3><a href='/ui/dashboard'>Back to your dashboard</a>",
        status_code=403,
    )


def _safe_admin_path(value: str) -> str:
    """Only ever redirect back to a page inside /admin on this site."""
    if value and value.startswith("/admin") and "//" not in value and "\\" not in value:
        return value
    return "/admin"


def _admin_page_user(request: Request, db: Session):
    """
    Returns (admin_user, None) or (None, response_to_return).

    Uses ONLY the separate admin cookie, so a normal user logging in or out in
    another tab of the same browser does not affect this admin session.
    """
    user = user_from_token(db, request.cookies.get(auth.ADMIN_ACCESS_COOKIE))
    if user:
        # Re-checked on every request: a demoted/disabled admin loses access immediately.
        return (user, None) if user.is_admin else (None, _forbidden())

    here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    if request.method != "GET":
        here = "/admin/users" if "/users" in request.url.path else "/admin"

    # Admin session expired: renew it from the admin refresh cookie.
    if request.cookies.get(auth.ADMIN_REFRESH_COOKIE):
        return None, RedirectResponse(f"/admin/refresh?next={quote(here)}", status_code=302)

    # Logged in on the normal site as an admin (e.g. from before this change):
    # start an admin session from it.
    normal_user = user_from_token(db, request.cookies.get("access_token"))
    if normal_user and normal_user.is_admin:
        return None, auth.set_admin_cookies(RedirectResponse(here, status_code=303), normal_user.id)
    if normal_user:
        return None, _forbidden()

    return None, RedirectResponse("/ui/login", status_code=302)


def _render(request: Request, name: str, admin: models.User, **context):
    flash = MESSAGES.get(request.query_params.get("msg", ""))
    context.update({
        "admin": admin,
        "csrf_token": auth.csrf_token_for(request.cookies.get(auth.ADMIN_ACCESS_COOKIE)),
        "flash": flash,
    })
    return templates.TemplateResponse(request=request, name=name, context=context)


def _check_csrf(request: Request, submitted: str) -> bool:
    return auth.csrf_token_valid(request.cookies.get(auth.ADMIN_ACCESS_COOKIE), submitted)


def _back(request: Request, default: str, msg: str) -> RedirectResponse:
    # Only redirect back within /admin (never to an external site).
    target = request.headers.get("referer", "")
    path = default
    if "/admin" in target:
        path = target[target.index("/admin"):]
        path = path.split("#")[0]
    sep = "&" if "?" in path else "?"
    # drop any previous msg=... before adding the new one
    if "msg=" in path:
        base, _, query = path.partition("?")
        kept = "&".join(p for p in query.split("&") if p and not p.startswith("msg="))
        path = base + ("?" + kept if kept else "")
        sep = "&" if "?" in path else "?"
    return RedirectResponse(f"{path}{sep}msg={msg}", status_code=303)


# =========================================================
# ADMIN SESSION
# =========================================================
@router.get("/refresh")
def admin_refresh(request: Request, next: str = "/admin", db: Session = Depends(get_db)):
    """Issue a fresh admin session from the admin refresh cookie."""
    token = request.cookies.get(auth.ADMIN_REFRESH_COOKIE)
    user_id = auth.verify_refresh_token(token) if token else None
    user = db.get(models.User, user_id) if user_id else None

    if not user or not user.is_active or not user.is_admin:
        return auth.clear_admin_cookies(RedirectResponse("/ui/login", status_code=302))

    response = RedirectResponse(_safe_admin_path(next), status_code=302)
    return auth.set_admin_cookies(response, user.id, remember_me=auth.refresh_token_is_remember_me(token))


@router.get("/logout")
def admin_logout(request: Request, db: Session = Depends(get_db)):
    """End the admin session. Also logs out of the normal site if that is the same admin."""
    response = auth.clear_admin_cookies(RedirectResponse("/ui/login", status_code=302))

    admin_user = user_from_token(db, request.cookies.get(auth.ADMIN_ACCESS_COOKIE))
    normal_user = user_from_token(db, request.cookies.get("access_token"))
    if admin_user and normal_user and admin_user.id == normal_user.id:
        auth.clear_auth_cookies(response)
    return response


# =========================================================
# HTML PAGES
# =========================================================
@router.get("", response_class=HTMLResponse)
def admin_dashboard(request: Request, db: Session = Depends(get_db)):
    admin, deny = _admin_page_user(request, db)
    if deny:
        return deny

    return _render(
        request, "admin_dashboard.html", admin,
        stats=get_stats(db),
        monthly=monthly_totals(db),
        categories=category_totals(db),
        top_users=top_spenders(db),
    )


@router.get("/users", response_class=HTMLResponse)
def admin_users(
    request: Request,
    q: str = "",
    status: str = "all",
    role: str = "all",
    page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
):
    admin, deny = _admin_page_user(request, db)
    if deny:
        return deny

    query = search_users(db, q, status, role)
    total = query.count()
    rows = query.offset((page - 1) * USERS_PAGE_SIZE).limit(USERS_PAGE_SIZE).all()

    return _render(
        request, "admin_users.html", admin,
        users=[_to_user_admin(u, c, t) for u, c, t in rows],
        q=q, status=status, role=role, page=page, total=total,
        pages=max(1, -(-total // USERS_PAGE_SIZE)),
    )


@router.post("/users/{user_id}/disable")
def admin_disable_user(request: Request, user_id: int, csrf_token: str = Form(""), db: Session = Depends(get_db)):
    admin, deny = _admin_page_user(request, db)
    if deny:
        return deny
    if not _check_csrf(request, csrf_token):
        return _back(request, "/admin/users", "csrf")
    if user_id == admin.id:
        return _back(request, "/admin/users", "self")

    user = db.get(models.User, user_id)
    if not user:
        return _back(request, "/admin/users", "notfound")

    user.is_active = False
    db.commit()
    return _back(request, "/admin/users", "disabled")


@router.post("/users/{user_id}/enable")
def admin_enable_user(request: Request, user_id: int, csrf_token: str = Form(""), db: Session = Depends(get_db)):
    admin, deny = _admin_page_user(request, db)
    if deny:
        return deny
    if not _check_csrf(request, csrf_token):
        return _back(request, "/admin/users", "csrf")

    user = db.get(models.User, user_id)
    if not user:
        return _back(request, "/admin/users", "notfound")

    user.is_active = True
    db.commit()
    return _back(request, "/admin/users", "enabled")


@router.post("/users/{user_id}/delete")
def admin_delete_user(request: Request, user_id: int, csrf_token: str = Form(""), db: Session = Depends(get_db)):
    """
    Permanently delete a NORMAL user and all of their expenses.

    Guards: CSRF token required, you can't delete yourself, and admin accounts
    can't be deleted here (demote them from the command line first), so a
    stolen admin session can't wipe out the other administrators.
    """
    admin, deny = _admin_page_user(request, db)
    if deny:
        return deny
    if not _check_csrf(request, csrf_token):
        return _back(request, "/admin/users", "csrf")
    if user_id == admin.id:
        return _back(request, "/admin/users", "self_delete")

    user = db.get(models.User, user_id)
    if not user:
        return _back(request, "/admin/users", "notfound")
    if user.is_admin:
        return _back(request, "/admin/users", "admin_delete")

    # Expenses reference the user, so remove them first, then the user, in one transaction.
    db.query(models.Expense).filter(models.Expense.owner_id == user.id).delete(synchronize_session=False)
    db.delete(user)
    db.commit()
    return _back(request, "/admin/users", "user_deleted")


@router.get("/expenses", response_class=HTMLResponse)
def admin_expenses(
    request: Request,
    q: str = "",
    category: str = "",
    username: str = "",
    date_from: str = "",
    date_to: str = "",
    page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
):
    admin, deny = _admin_page_user(request, db)
    if deny:
        return deny

    query = search_expenses(db, q, category, username, _parse_date(date_from), _parse_date(date_to))
    total = query.count()
    filtered_sum = sum(float(e.amount or 0) for e, _ in query.all())
    rows = query.offset((page - 1) * EXPENSES_PAGE_SIZE).limit(EXPENSES_PAGE_SIZE).all()

    categories = [c for (c,) in db.query(models.Expense.category).distinct().order_by(models.Expense.category) if c]

    return _render(
        request, "admin_expenses.html", admin,
        expenses=rows, categories=categories,
        q=q, category=category, username=username, date_from=date_from, date_to=date_to,
        page=page, total=total, filtered_sum=filtered_sum,
        pages=max(1, -(-total // EXPENSES_PAGE_SIZE)),
    )


@router.post("/expenses/{expense_id}/delete")
def admin_delete_expense(request: Request, expense_id: int, csrf_token: str = Form(""), db: Session = Depends(get_db)):
    admin, deny = _admin_page_user(request, db)
    if deny:
        return deny
    if not _check_csrf(request, csrf_token):
        return _back(request, "/admin/expenses", "csrf")

    expense = db.get(models.Expense, expense_id)
    if not expense:
        return _back(request, "/admin/expenses", "notfound")

    db.delete(expense)
    db.commit()
    return _back(request, "/admin/expenses", "deleted")


@router.get("/reports/pdf")
def admin_pdf_report(
    request: Request,
    date_from: str = "",
    date_to: str = "",
    db: Session = Depends(get_db),
):
    admin, deny = _admin_page_user(request, db)
    if deny:
        return deny

    d_from, d_to = _parse_date(date_from), _parse_date(date_to)
    expenses = [
        (e, username) for e, username in
        search_expenses(db, date_from=d_from, date_to=d_to)
        .order_by(None).order_by(models.Expense.expense_date, models.Expense.id).all()
    ]

    file_path = generate_admin_pdf(
        stats=get_stats(db),
        monthly=monthly_totals(db),
        categories=category_totals(db),
        top_users=top_spenders(db, limit=10),
        expenses=expenses,
        generated_by=admin.username,
        period=(d_from, d_to),
    )
    return FileResponse(
        file_path,
        media_type="application/pdf",
        filename="admin_expense_report.pdf",
        background=BackgroundTask(remove_file, file_path),
    )


# =========================================================
# JSON API
# =========================================================
@router.get("/api/stats", response_model=schemas.AdminStats)
def api_stats(db: Session = Depends(get_db), admin: models.User = Depends(get_current_admin)):
    return get_stats(db)


@router.get("/api/users", response_model=list[schemas.UserAdminResponse])
def api_users(
    q: str = "",
    status: str = "all",
    role: str = "all",
    db: Session = Depends(get_db),
    admin: models.User = Depends(get_current_admin),
):
    return [_to_user_admin(u, c, t) for u, c, t in search_users(db, q, status, role).all()]


@router.patch("/api/users/{user_id}/status", response_model=schemas.UserAdminResponse)
def api_set_user_status(
    user_id: int,
    is_active: bool,
    db: Session = Depends(get_db),
    admin: models.User = Depends(get_current_admin),
):
    if user_id == admin.id and not is_active:
        raise HTTPException(status_code=400, detail="You cannot disable your own account")
    user = db.get(models.User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_active = is_active
    db.commit()
    row = search_users(db).filter(models.User.id == user_id).first()
    return _to_user_admin(*row)


@router.get("/api/analytics/monthly")
def api_monthly(db: Session = Depends(get_db), admin: models.User = Depends(get_current_admin)):
    return monthly_totals(db)


@router.get("/api/analytics/category")
def api_category(db: Session = Depends(get_db), admin: models.User = Depends(get_current_admin)):
    return category_totals(db)
