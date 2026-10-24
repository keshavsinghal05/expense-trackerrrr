
import os
import base64
from pathlib import Path
from dotenv import load_dotenv
import resend

load_dotenv()


async def send_email(
    email: str,
    body: str,
    attachments: list[str] | None = None
):
    api_key = os.getenv("RESEND_API_KEY")

    if not api_key:
        raise RuntimeError("RESEND_API_KEY is not configured.")

    resend.api_key = api_key

    sender = os.getenv(
        "RESEND_FROM",
        "onboarding@resend.dev"
    )

    email_attachments = []

    for file_path in attachments or []:
        path = Path(file_path)

        if not path.is_file():
            raise FileNotFoundError(
                f"Email attachment not found: {path}"
            )

        encoded_file = base64.b64encode(
            path.read_bytes()
        ).decode("utf-8")

        email_attachments.append({
            "filename": path.name,
            "content": encoded_file,
        })

    params = {
        "from": sender,
        "to": [email],
        "subject": "Monthly Expense Report",
        "html": body,
    }

    if email_attachments:
        params["attachments"] = email_attachments

    try:
        result = await resend.Emails.send_async(params)
        print("Email sent successfully:", result)
        return result

    except Exception as e:
        print("RESEND EMAIL ERROR:", repr(e))
        raise
