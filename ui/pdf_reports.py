import tempfile
from pathlib import Path
from datetime import datetime

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def generate_pdf(expenses, filename=None):

    if filename is None:
        tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
        filename = tmp_file.name
        tmp_file.close()
    else:
        filename = str(Path(filename).resolve())
        Path(filename).parent.mkdir(parents=True, exist_ok=True)

    c = canvas.Canvas(filename, pagesize=letter)
    page_number = 1

    def draw_header():
        c.setFont("Helvetica-Bold", 16)
        c.drawString(50, 755, "Expense Report")
        c.setFont("Helvetica", 10)
        c.drawString(50, 740, f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
        c.drawRightString(560, 740, f"Page {page_number}")
        c.line(50, 735, 560, 735)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(50, 715, "Date")
        c.drawString(140, 715, "Category")
        c.drawString(280, 715, "Description")
        c.drawRightString(560, 715, "Amount")

    draw_header()

    y = 695
    c.setFont("Helvetica", 11)
    total = 0

    if not expenses:
        c.drawString(50, y, "No expenses available.")
        y -= 20
    else:
        for e in expenses:
            if y < 80:
                c.showPage()
                page_number_value = page_number + 1
                page_number = page_number_value
                draw_header()
                y = 695
                c.setFont("Helvetica", 11)

            c.drawString(50, y, str(e.expense_date))
            c.drawString(140, y, str(e.category))
            c.drawString(280, y, str(e.description)[:40])
            c.drawRightString(560, y, f"{float(e.amount):.2f}")
            y -= 18
            total += float(e.amount)

    if y < 80:
        c.showPage()
        page_number += 1
        draw_header()
        y = 695

    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, y - 20, f"Total Spending: {total:.2f}")

    c.save()
    return filename


def _new_pdf_path():
    tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    tmp_file.close()
    return tmp_file.name


def generate_admin_pdf(stats, monthly, categories, top_users, expenses, generated_by="", period=(None, None)):
    """
    Application-wide report for administrators.

    stats      - schemas.AdminStats
    monthly    - [{"month", "total", "count"}]
    categories - [{"category", "total", "count"}]
    top_users  - [{"username", "total", "count"}]
    expenses   - [(Expense, owner_username)]
    """
    filename = _new_pdf_path()
    c = canvas.Canvas(filename, pagesize=letter)
    state = {"page": 1, "y": 0}

    def header():
        c.setFont("Helvetica-Bold", 16)
        c.drawString(50, 755, "Expense Tracker - Admin Report")
        c.setFont("Helvetica", 9)
        c.drawString(50, 741, f"Generated {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')} by {generated_by}")
        c.drawRightString(560, 741, f"Page {state['page']}")
        c.line(50, 735, 560, 735)
        state["y"] = 712

    def need(space):
        if state["y"] - space < 60:
            c.showPage()
            state["page"] += 1
            header()

    def heading(text):
        need(40)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(50, state["y"], text)
        state["y"] -= 20

    def row(cells, bold=False):
        """cells: list of (x, text, align) where align is 'l' or 'r'."""
        need(16)
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 10)
        for x, text, align in cells:
            if align == "r":
                c.drawRightString(x, state["y"], str(text))
            else:
                c.drawString(x, state["y"], str(text))
        state["y"] -= 15

    header()

    # ---- Summary
    heading("Summary")
    summary = [
        ("Total users", stats.total_users),
        ("Active users", stats.active_users),
        ("Disabled users", stats.disabled_users),
        ("Administrators", stats.admin_users),
        ("Total expenses", stats.total_expenses),
        ("Total spending", f"{stats.total_spending:.2f}"),
        ("Spending this month", f"{stats.this_month_spending:.2f}"),
    ]
    for label, value in summary:
        row([(60, label, "l"), (300, value, "r")])
    state["y"] -= 10

    # ---- Monthly
    heading("Monthly spending")
    row([(60, "Month", "l"), (220, "Expenses", "r"), (330, "Total", "r")], bold=True)
    for m in monthly or [{"month": "-", "count": 0, "total": 0}]:
        row([(60, m["month"], "l"), (220, m["count"], "r"), (330, f"{m['total']:.2f}", "r")])
    state["y"] -= 10

    # ---- Category
    heading("Spending by category")
    grand = sum(cat["total"] for cat in categories) or 1
    row([(60, "Category", "l"), (300, "Expenses", "r"), (400, "Total", "r"), (480, "Share", "r")], bold=True)
    for cat in categories:
        row([(60, str(cat["category"])[:35], "l"), (300, cat["count"], "r"),
             (400, f"{cat['total']:.2f}", "r"), (480, f"{cat['total'] * 100 / grand:.1f}%", "r")])
    state["y"] -= 10

    # ---- Top users
    heading("Top spenders")
    row([(60, "User", "l"), (300, "Expenses", "r"), (400, "Total", "r")], bold=True)
    for u in top_users:
        row([(60, str(u["username"])[:35], "l"), (300, u["count"], "r"), (400, f"{u['total']:.2f}", "r")])
    state["y"] -= 10

    # ---- All expenses
    d_from, d_to = period
    title = "All expenses"
    if d_from or d_to:
        title += f" ({d_from or '...'} to {d_to or '...'})"
    heading(title)
    row([(50, "Date", "l"), (125, "User", "l"), (220, "Category", "l"), (330, "Description", "l"), (560, "Amount", "r")], bold=True)
    total = 0.0
    if not expenses:
        row([(50, "No expenses.", "l")])
    for e, username in expenses:
        amount = float(e.amount or 0)
        total += amount
        row([
            (50, e.expense_date or "", "l"),
            (125, str(username or "-")[:15], "l"),
            (220, str(e.category or "")[:16], "l"),
            (330, str(e.description or "")[:34], "l"),
            (560, f"{amount:.2f}", "r"),
        ])
    state["y"] -= 5
    row([(50, "Total", "l"), (560, f"{total:.2f}", "r")], bold=True)

    c.save()
    return filename