# Backend setup: database, secrets and admin panel

## 1. Why accounts disappeared on Render
Without `DATABASE_URL`, the app stores data in the SQLite file `bash/expenses.db`.
Render's disk is temporary, so that file is wiped on every redeploy/restart and
all users vanish. The fix is a hosted PostgreSQL database.

## 2. Create a free PostgreSQL database
Use [Neon](https://neon.tech) or [Supabase](https://supabase.com) (free plans that
don't expire; Render's free Postgres is deleted after 30 days).
Copy its connection string, e.g. `postgresql://user:pass@host/dbname?sslmode=require`.

## 3. Render environment variables (service → Environment)
| Name | Value |
|---|---|
| `DATABASE_URL` | the Postgres connection string |
| `SECRET_KEY` | output of `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `RESEND_API_KEY` | your Resend key (for email reports) |

`SECRET_KEY` is **required**: the app refuses to start on Render without it.
Start command: `uvicorn bash.main:app --host 0.0.0.0 --port $PORT`

Tables and the new columns (`role`, `is_active`, `created_at`) are created
automatically on startup. Existing rows are kept; existing users become normal, active users.

## Email reports for every user (Brevo)
Resend's default sender (`onboarding@resend.dev`) can only email the Resend
account owner, so other users' "Email PDF Report" fails. Brevo sends to any
address for free (300/day) and needs no domain:

1. Sign up at https://www.brevo.com (free plan).
2. **Senders, domains & dedicated IPs → Senders → Add a sender**: add your Gmail
   and click the confirmation link Brevo emails you.
3. **SMTP & API → API keys → Generate a new API key** (starts with `xkeysib-`).
4. In Render → Environment add:
   - `BREVO_API_KEY` = the key
   - `BREVO_SENDER_EMAIL` = the Gmail you verified in step 2
   - `BREVO_SENDER_NAME` = `Expense Tracker` (optional)
5. Redeploy. Each user's report goes only to their own registered email.

Mail sent "from" a Gmail address through Brevo can land in Spam at first; ask
users to mark it "Not spam". Problems are written to Render → Logs.

## 4. Create the first administrator
There is no default admin and no way to become admin from the website.
1. Register a normal account on the website.
2. Promote it (locally, or in Render's **Shell** tab):
   ```
   python -m bash.create_admin promote <username>
   ```
Other commands: `create <username>` (prompts for email + hidden password),
`demote <username>`, `list`.

To run it locally against the production database, set `DATABASE_URL` in your
terminal first (PowerShell: `$env:DATABASE_URL = "postgresql://..."`).

## 5. Admin panel
Log in as an admin → you land on `/admin`.
- **Dashboard**: user/expense totals, monthly + category charts, top spenders
- **Users**: search, filter by status/role, disable / reactivate
- **Expenses**: all users' expenses, filters, delete
- **PDF Report**: app-wide report (optionally for a date range)

JSON API (needs admin): `/admin/api/stats`, `/admin/api/users`,
`/admin/api/analytics/monthly`, `/admin/api/analytics/category`.

## 6. Run locally and test
```
pip install -r requirements-dev.txt
uvicorn bash.main:app --reload
python -m pytest
```
