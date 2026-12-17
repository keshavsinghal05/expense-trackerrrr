import html
import os
import re
from pathlib import Path
from datetime import datetime

from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask

from bash.config import logger
from bash.database import SessionLocal
from bash import models, auth
from bash.dependencies import user_from_token
from .pdf_reports import generate_pdf
from .email import send_email

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR))

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
MIN_PASSWORD_LENGTH = 8


def remove_file(path: str):
    """Delete a temporary file once it has been sent to the browser."""
    try:
        os.remove(path)
    except OSError:
        pass


# =========================
# LOGIN PAGE
# =========================
@router.get("/ui/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="login.html"
    )


# =========================
# LOGIN ACTION
# =========================
@router.post("/ui/login")
def login_user(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    remember_me: bool = Form(False)
):

    with SessionLocal() as db:
        user = db.query(models.User).filter(
            models.User.username == username.strip()
        ).first()

    if not user:
        auth.dummy_verify()

    if not user or not auth.verify_password(password, user.password):
        # BUG FIX: this `return` was missing before, so a wrong password still logged in.
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "Invalid credentials"},
            status_code=401,
        )

    if not user.is_active:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "This account has been disabled. Please contact the administrator."},
            status_code=403,
        )

    target = "/admin" if user.is_admin else "/ui/dashboard"
    response = RedirectResponse(url=target, status_code=302)
    auth.set_auth_cookies(response, user.id, remember_me=remember_me)
    if user.is_admin:
        # Separate admin-panel session (cookie only sent to /admin), so logging in
        # as another user in a different tab won't log this admin out.
        auth.set_admin_cookies(response, user.id, remember_me=remember_me)
    return response


# =========================
# REGISTER PAGE
# =========================
@router.get("/ui/register", response_class=HTMLResponse)
def register_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="register.html"
    )


# =========================
# REGISTER ACTION
# =========================
@router.post("/ui/register")
def register_user(
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...)
):

    def form_error(message: str):
        return templates.TemplateResponse(
            request=request,
            name="register.html",
            context={"error": message},
            status_code=400,
        )

    username = username.strip()
    email = email.strip().lower()

    if not USERNAME_RE.match(username):
        return form_error("Username must be 3-30 characters: letters, numbers, _ . -")

    if not EMAIL_RE.match(email):
        return form_error("Please enter a valid email address")

    if len(password) < MIN_PASSWORD_LENGTH:
        return form_error(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")

    if len(password.encode("utf-8")) > 72:
        return form_error("Password is too long (max 72 bytes)")

    if password != confirm_password:
        return form_error("Passwords do not match")

    with SessionLocal() as db:
        existing_user = db.query(models.User).filter(
            (models.User.username == username) | (models.User.email == email)
        ).first()

        if existing_user:
            return form_error("Username or email already registered")

        # Public registration can only ever create a normal user.
        # `role` is set explicitly here and is never read from the form.
        new_user = models.User(
            username=username,
            email=email,
            password=auth.hash_password(password),
            role=models.ROLE_USER,
            is_active=True,
        )

        db.add(new_user)
        db.commit()

    return templates.TemplateResponse(
        request=request,
        name="register.html",
        context={
            "success": "Account created successfully. You can now log in."
        }
    )


# =========================
# REFRESH SESSION
# =========================
@router.get("/ui/refresh")
def refresh_session(request: Request):
    refresh_token = request.cookies.get("refresh_token")

    if not refresh_token:
        return RedirectResponse("/ui/login")

    user_id = auth.verify_refresh_token(refresh_token)

    user = None
    if user_id:
        with SessionLocal() as db:
            user = db.query(models.User).filter(models.User.id == user_id).first()

    # Deleted or disabled accounts can't renew their session.
    if not user or not user.is_active:
        return auth.clear_auth_cookies(RedirectResponse("/ui/login"))

    target = "/admin" if user.is_admin else "/ui/dashboard"
    response = RedirectResponse(url=target, status_code=302)
    return auth.set_auth_cookies(
        response, user.id, remember_me=auth.refresh_token_is_remember_me(refresh_token)
    )


# =========================
# GET CURRENT USER
# =========================
def get_current_user(request: Request):
    """Logged-in, active user from the access_token cookie, or None."""
    with SessionLocal() as db:
        return user_from_token(db, request.cookies.get("access_token"))


# =========================
# DASHBOARD
# =========================
@router.get("/ui/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):

    user = get_current_user(request)

    if not user:
        return RedirectResponse("/ui/refresh")

    with SessionLocal() as db:
        expenses = db.query(models.Expense).filter(
            models.Expense.owner_id == user.id
        ).order_by(models.Expense.expense_date.desc()).all()

    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "expenses": expenses,
            "user": user,
            "total": sum(float(e.amount or 0) for e in expenses),
        }
    )


# =========================
# ADD EXPENSE PAGE
# =========================
@router.get("/ui/add-expense", response_class=HTMLResponse)
def add_page(request: Request):

    user = get_current_user(request)

    if not user:
        return RedirectResponse("/ui/refresh")

    return templates.TemplateResponse(
        request=request,
        name="add_expenses.html",
        context={}
    )

# =========================
# SAVE EXPENSE
# =========================
@router.post("/ui/add-expense")
def save_expense(
    request: Request,
    amount: float = Form(...),
    category: str = Form(...),
    description: str = Form(""),
    expense_date: str = Form(...)
):

    user = get_current_user(request)

    if not user:
        return RedirectResponse("/ui/refresh", status_code=302)

    def form_error(message: str):
        return templates.TemplateResponse(
            request=request,
            name="add_expenses.html",
            context={"error": message},
            status_code=400,
        )

    if not (0 < amount <= 10_000_000):
        return form_error("Amount must be greater than 0")

    category = category.strip()[:50]
    if not category:
        return form_error("Category is required")

    try:
        parsed_date = datetime.strptime(expense_date, "%Y-%m-%d").date()
    except ValueError:
        return form_error("Invalid date")

    with SessionLocal() as db:
        expense = models.Expense(
            amount=amount,
            category=category,
            description=description.strip()[:255],
            expense_date=parsed_date,
            owner_id=user.id
        )

        db.add(expense)
        db.commit()

    return RedirectResponse("/ui/dashboard", status_code=302)


# =========================
# DOWNLOAD PDF REPORT
# =========================
@router.get("/ui/download-pdf")
def download_pdf(request: Request):

    user = get_current_user(request)

    if not user:
        return RedirectResponse("/ui/refresh")

    with SessionLocal() as db:
        expenses = db.query(models.Expense).filter(
            models.Expense.owner_id == user.id
        ).order_by(models.Expense.expense_date).all()

    file_path = generate_pdf(expenses)

    return FileResponse(
        file_path,
        media_type="application/pdf",
        filename="expense_report.pdf",
        background=BackgroundTask(remove_file, file_path),
    )


# =========================
# EMAIL PDF REPORT
# =========================
@router.get("/ui/email-report")
async def email_report(request: Request):
    user = get_current_user(request)

    if not user:
        return RedirectResponse("/ui/refresh")

    with SessionLocal() as db:
        expenses = db.query(models.Expense).filter(
            models.Expense.owner_id == user.id
        ).order_by(models.Expense.expense_date).all()

    file_path = generate_pdf(expenses)

    try:
        # Always the logged-in user's OWN registered address: users can't send to anyone else.
        await send_email(
            user.email,
            f"<p>Hello {html.escape(user.username)},</p>"
            f"<p>Your expense report ({len(expenses)} expenses) is attached as a PDF.</p>",
            attachments=[file_path]
        )
        return HTMLResponse(
            f"Your report was emailed to <strong>{html.escape(user.email)}</strong>. "
            "If you don't see it within a few minutes, check your Spam folder. "
            "<a href='/ui/dashboard'>Back to dashboard</a>"
        )

    except Exception:
        # Full details go to the server log only; users never see internal errors/keys.
        logger.exception("Failed to send report email for user id %s", user.id)
        return HTMLResponse(
            "Sorry, the email could not be sent right now. <a href='/ui/dashboard'>Back to dashboard</a>",
            status_code=502,
        )
    finally:
        remove_file(file_path)


# =========================
# LOGOUT
# =========================
@router.get("/ui/logout")
def logout():
    return auth.clear_auth_cookies(RedirectResponse("/ui/login"))
