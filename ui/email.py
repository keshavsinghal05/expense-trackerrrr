"""
Sending report emails.

Two providers are supported; the first one that is configured is used:

1. Brevo  (BREVO_API_KEY + BREVO_SENDER_EMAIL)  <- recommended
   Free plan: 300 emails/day to ANY address. No domain needed: you only verify
   your own sender address (e.g. your Gmail) once in Brevo.

2. Resend (RESEND_API_KEY, optional RESEND_FROM)
   Without a verified domain Resend only delivers to the Resend account owner's
   own address, so other users' emails are rejected.

Both use HTTPS APIs (not SMTP), which works on Render's free plan.
Each user's report is only ever sent to that user's own registered email.
"""
import base64
import logging
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("expense_tracker")

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
SUBJECT = "Your Expense Report"


class EmailNotConfigured(RuntimeError):
    pass


def _read_attachments(attachments):
    files = []
    for file_path in attachments or []:
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Email attachment not found: {path}")
        files.append((path.name, base64.b64encode(path.read_bytes()).decode("ascii")))
    return files


def email_provider() -> str:
    """Name of the provider that will be used: 'brevo', 'resend' or 'none'."""
    if os.getenv("BREVO_API_KEY", "").strip() and os.getenv("BREVO_SENDER_EMAIL", "").strip():
        return "brevo"
    if os.getenv("RESEND_API_KEY", "").strip():
        return "resend"
    return "none"


async def _send_brevo(email: str, body: str, files, subject: str):
    payload = {
        "sender": {
            "email": os.getenv("BREVO_SENDER_EMAIL").strip(),
            "name": os.getenv("BREVO_SENDER_NAME", "Expense Tracker").strip() or "Expense Tracker",
        },
        "to": [{"email": email}],
        "subject": subject,
        "htmlContent": body,
    }
    if files:
        payload["attachment"] = [{"name": name, "content": content} for name, content in files]

    headers = {
        "api-key": os.getenv("BREVO_API_KEY").strip(),
        "accept": "application/json",
        "content-type": "application/json",
    }

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(BREVO_URL, json=payload, headers=headers)

    if response.status_code >= 400:
        # Brevo explains the problem in the body (bad key, unverified sender, ...).
        raise RuntimeError(f"Brevo rejected the email ({response.status_code}): {response.text[:300]}")

    return response.json() if response.content else {}


async def _send_resend(email: str, body: str, files, subject: str):
    import resend  # only needed when Resend is the provider

    resend.api_key = os.getenv("RESEND_API_KEY").strip()
    params = {
        "from": os.getenv("RESEND_FROM", "onboarding@resend.dev"),
        "to": [email],
        "subject": subject,
        "html": body,
    }
    if files:
        params["attachments"] = [{"filename": name, "content": content} for name, content in files]

    return await resend.Emails.send_async(params)


async def send_email(
    email: str,
    body: str,
    attachments: list[str] | None = None,
    subject: str = SUBJECT,
):
    provider = email_provider()
    if provider == "none":
        raise EmailNotConfigured(
            "No email provider configured: set BREVO_API_KEY and BREVO_SENDER_EMAIL (or RESEND_API_KEY)."
        )

    files = _read_attachments(attachments)

    try:
        if provider == "brevo":
            result = await _send_brevo(email, body, files, subject)
        else:
            result = await _send_resend(email, body, files, subject)
    except Exception:
        # Details go to the server log (visible in Render's Logs tab), never to the user.
        logger.exception("Sending email via %s failed", provider)
        raise

    logger.info("Report email sent via %s", provider)
    return result
