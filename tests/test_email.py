import asyncio
import base64
import os

import httpx
import pytest

import ui.email as email_mod
import ui.ui as ui_mod
from conftest import make_user, add_expense, login

EMAIL_VARS = ["BREVO_API_KEY", "BREVO_SENDER_EMAIL", "BREVO_SENDER_NAME", "RESEND_API_KEY", "RESEND_FROM"]


@pytest.fixture(autouse=True)
def no_email_env(monkeypatch):
    for name in EMAIL_VARS:
        monkeypatch.delenv(name, raising=False)


def use_brevo(monkeypatch):
    monkeypatch.setenv("BREVO_API_KEY", "xkeysib-test")
    monkeypatch.setenv("BREVO_SENDER_EMAIL", "sender@example.com")


def test_provider_selection(monkeypatch):
    assert email_mod.email_provider() == "none"
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    assert email_mod.email_provider() == "resend"
    use_brevo(monkeypatch)
    assert email_mod.email_provider() == "brevo"  # Brevo wins when both are set


def test_brevo_sends_to_given_address_with_pdf(monkeypatch, tmp_path):
    use_brevo(monkeypatch)
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    captured = {}

    async def fake_post(self, url, json=None, headers=None):
        captured.update(url=url, json=json, headers=headers)
        return httpx.Response(201, json={"messageId": "<abc@brevo>"})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    result = asyncio.run(email_mod.send_email("student@gmail.com", "<p>hi</p>", attachments=[str(pdf)]))

    assert result == {"messageId": "<abc@brevo>"}
    assert captured["url"] == "https://api.brevo.com/v3/smtp/email"
    assert captured["headers"]["api-key"] == "xkeysib-test"
    body = captured["json"]
    assert body["to"] == [{"email": "student@gmail.com"}]
    assert body["sender"]["email"] == "sender@example.com"
    assert body["attachment"][0]["name"] == "report.pdf"
    assert base64.b64decode(body["attachment"][0]["content"]) == b"%PDF-1.4 test"


def test_brevo_error_is_raised(monkeypatch):
    use_brevo(monkeypatch)

    async def fake_post(self, url, json=None, headers=None):
        return httpx.Response(400, json={"code": "unauthorized", "message": "sender not verified"})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    with pytest.raises(RuntimeError, match="Brevo rejected"):
        asyncio.run(email_mod.send_email("a@b.com", "<p>x</p>"))


def test_not_configured_raises():
    with pytest.raises(email_mod.EmailNotConfigured):
        asyncio.run(email_mod.send_email("a@b.com", "<p>x</p>"))


def test_email_report_goes_to_logged_in_users_own_address(monkeypatch):
    alice = make_user("alice", email="alice@gmail.com")
    bob = make_user("bob", email="bob@gmail.com")
    add_expense(alice, 12)
    add_expense(bob, 99)
    sent = []

    async def fake_send(to, body, attachments=None, subject=None):
        assert os.path.isfile(attachments[0])
        sent.append((to, body, attachments[0]))

    monkeypatch.setattr(ui_mod, "send_email", fake_send)

    client, _ = login("alice")
    r = client.get("/ui/email-report")

    assert r.status_code == 200 and "alice@gmail.com" in r.text
    assert len(sent) == 1
    to, body, pdf_path = sent[0]
    assert to == "alice@gmail.com"        # never bob's or the admin's address
    assert "1 expenses" in body           # only alice's own expenses
    assert not os.path.exists(pdf_path)   # temp PDF cleaned up


def test_email_report_failure_shows_friendly_message(monkeypatch):
    make_user("alice")

    async def failing_send(*args, **kwargs):
        raise RuntimeError("Brevo rejected the email (401): secret-ish details")

    monkeypatch.setattr(ui_mod, "send_email", failing_send)
    client, _ = login("alice")
    r = client.get("/ui/email-report")
    assert r.status_code == 502
    assert "could not be sent" in r.text and "secret-ish" not in r.text
