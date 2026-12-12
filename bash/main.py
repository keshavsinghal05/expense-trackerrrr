from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import RedirectResponse

from . import config
from .database import Base, engine
from .migrations import run_migrations

# import routers from this package
from . import users, expenses, reports, admin
from ui.ui import router as ui_router

app = FastAPI(
    title="Expense Tracker",
    docs_url="/docs" if config.ENABLE_DOCS else None,
    redoc_url="/redoc" if config.ENABLE_DOCS else None,
    openapi_url="/openapi.json" if config.ENABLE_DOCS else None,
)

# Create any missing tables, then add any missing columns (role, is_active, ...).
Base.metadata.create_all(bind=engine)
run_migrations(engine)

# register routers
app.include_router(users.router)
app.include_router(expenses.router)
app.include_router(reports.router)
app.include_router(admin.router)
app.include_router(ui_router)

# templates + static (optional)
try:
    app.mount("/static", StaticFiles(directory="app/static"), name="static")
    templates = Jinja2Templates(directory="app/templates")
except Exception:
    templates = None


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if config.COOKIE_SECURE:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


@app.get("/")
def root():
    return RedirectResponse(url="/ui/login")
