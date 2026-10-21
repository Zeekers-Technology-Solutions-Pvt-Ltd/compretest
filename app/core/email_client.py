"""
SMTP email client used to send quiz-result emails to students/guests.

Uses only the Python standard library (smtplib/email) so no extra
dependency is required. Sending is synchronous under the hood, so callers
from async routes should run it via `starlette.concurrency.run_in_threadpool`
(see app/routers/user.py / app/routers/public.py) rather than awaiting it
directly.

Configure in project .env:

    SMTP_HOST=smtp.gmail.com
    SMTP_PORT=587
    SMTP_USERNAME=you@example.com
    SMTP_PASSWORD=app-password-here
    SMTP_FROM_EMAIL=you@example.com

Optional:

    SMTP_FROM_NAME=QuizV3
    SMTP_USE_TLS=true      # STARTTLS on the given port (default: true)
    SMTP_USE_SSL=false     # implicit TLS (e.g. port 465) instead of STARTTLS

If SMTP_HOST/SMTP_USERNAME/SMTP_PASSWORD aren't set, is_configured()
returns False and send_quiz_result_email() becomes a no-op (logged, not
raised) so a missing mail setup never breaks quiz submission.
"""

import os
import smtplib
import logging
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# ---------------------------------------------------------
# Environment
# ---------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BASE_DIR / ".env"

load_dotenv(ENV_FILE)

SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587") or 587)
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
SMTP_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL", SMTP_USERNAME).strip()
SMTP_FROM_NAME = os.getenv("SMTP_FROM_NAME", "QuizV3").strip()
SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "true").strip().lower() in {"1", "true", "yes", "on"}
SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "false").strip().lower() in {"1", "true", "yes", "on"}


def is_configured(smtp_config: dict | None = None) -> bool:
    """Return True when enough SMTP settings are present to attempt a
    send. When `smtp_config` is given (an organization's own settings --
    see get_org_smtp_config() in app/services/org_email.py) it's checked
    instead of the global .env values."""
    if smtp_config is not None:
        return bool(
            smtp_config.get("host") and smtp_config.get("username")
            and smtp_config.get("password") and smtp_config.get("from_email")
        )
    return bool(SMTP_HOST and SMTP_USERNAME and SMTP_PASSWORD and SMTP_FROM_EMAIL)


# ---------------------------------------------------------
# Low-level send
# ---------------------------------------------------------

def _send(to_email: str, subject: str, text_body: str, html_body: str | None = None, smtp_config: dict | None = None) -> None:
    """`smtp_config`, when given, is a fully-resolved per-organization
    override -- see get_org_smtp_config() in app/services/org_email.py,
    which already falls back to the global .env values for any field an
    org hasn't set. Every send_* function below accepts and threads this
    through, so an organization's students/admin get email delivered
    (and "From") via THEIR OWN mailbox once configured, rather than every
    organization on the platform sharing one sender identity."""
    cfg = smtp_config or {
        "host": SMTP_HOST, "port": SMTP_PORT, "username": SMTP_USERNAME,
        "password": SMTP_PASSWORD, "from_email": SMTP_FROM_EMAIL,
        "from_name": SMTP_FROM_NAME, "use_tls": SMTP_USE_TLS, "use_ssl": SMTP_USE_SSL,
    }
    if not is_configured(cfg):
        raise RuntimeError(
            "SMTP is not configured. Set SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD "
            "(and optionally SMTP_FROM_EMAIL/SMTP_FROM_NAME) in the project .env file, "
            "or configure this organization's own email settings under Organization settings."
        )

    from_name = cfg.get("from_name") or ""
    from_email = cfg["from_email"]

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{from_name} <{from_email}>" if from_name else from_email
    msg["To"] = to_email
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    host = cfg["host"]
    port = int(cfg.get("port") or 587)
    username = cfg["username"]
    password = cfg["password"]

    if cfg.get("use_ssl"):
        with smtplib.SMTP_SSL(host, port, timeout=15) as server:
            server.login(username, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            if cfg.get("use_tls", True):
                server.starttls()
            server.login(username, password)
            server.send_message(msg)


# ---------------------------------------------------------
# Quiz-result email
# ---------------------------------------------------------

def send_quiz_result_email(
    to_email: str,
    to_name: str,
    quiz_title: str,
    percentage: float,
    obtained_points: float,
    max_points: float,
    passed: bool | None,
    passing_percentage: float,
    show_results: bool = True,
    smtp_config: dict | None = None,
) -> None:
    """Best-effort quiz-result email. Raises on failure — callers should
    wrap this in try/except (it's called from inside a threadpool, see
    the submit routes) so a mail-server hiccup never fails a submission.
    """
    if not to_email:
        raise RuntimeError("No recipient email address available")

    subject = f"Your result for \"{quiz_title}\""

    if not show_results:
        # Admin turned results off for this quiz — send a minimal
        # confirmation instead of leaking the score.
        text_body = (
            f"Hi {to_name or 'there'},\n\n"
            f"Thanks for completing \"{quiz_title}\". Your submission has been recorded.\n"
            f"Results for this test are not shown automatically — your instructor will "
            f"share them separately if applicable.\n"
        )
        html_body = (
            f"<p>Hi {to_name or 'there'},</p>"
            f"<p>Thanks for completing <strong>{quiz_title}</strong>. Your submission has been recorded.</p>"
            f"<p>Results for this test are not shown automatically — your instructor will "
            f"share them separately if applicable.</p>"
        )
        _send(to_email, subject, text_body, html_body, smtp_config)
        return

    status_line = ""
    if passed is not None:
        status_line = "You PASSED this test." if passed else "You did not meet the passing mark."

    text_body = (
        f"Hi {to_name or 'there'},\n\n"
        f"Here are your results for \"{quiz_title}\":\n\n"
        f"  Score: {obtained_points}/{max_points} ({percentage}%)\n"
        f"  Passing mark: {passing_percentage}%\n"
        f"  {status_line}\n\n"
        f"Thanks for taking the test.\n"
    )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 480px;">
      <p>Hi {to_name or 'there'},</p>
      <p>Here are your results for <strong>{quiz_title}</strong>:</p>
      <table style="border-collapse: collapse; margin: 12px 0;">
        <tr><td style="padding:4px 12px 4px 0; color:#666;">Score</td>
            <td style="padding:4px 0; font-weight:bold;">{obtained_points}/{max_points} ({percentage}%)</td></tr>
        <tr><td style="padding:4px 12px 4px 0; color:#666;">Passing mark</td>
            <td style="padding:4px 0;">{passing_percentage}%</td></tr>
      </table>
      <p style="font-weight:bold; color:{'#16a34a' if passed else '#dc2626' if passed is not None else '#666'};">{status_line}</p>
      <p>Thanks for taking the test.</p>
    </div>
    """
    _send(to_email, subject, text_body, html_body, smtp_config)


def send_submission_ack_email(
    to_email: str,
    to_name: str,
    quiz_title: str,
    smtp_config: dict | None = None,
) -> None:
    """Confirms an exam was submitted -- deliberately separate from
    send_quiz_result_email above and NOT gated by quiz.send_result_email
    (that toggle is the admin's own call on whether to share a *score*;
    this is just "we received your submission", with no score/pass-fail
    info in it at all, so it's safe to always send). Called right after
    every successful submit -- see submit_quiz in app/routers/user.py and
    submit_public_attempt in app/routers/public.py -- best-effort, same
    raise-on-failure-for-the-caller-to-catch contract as the other send_*
    helpers here.
    """
    if not to_email:
        raise RuntimeError("No recipient email address available")

    subject = f"Submission received: \"{quiz_title}\""
    text_body = (
        f"Hi {to_name or 'there'},\n\n"
        f"This confirms your submission for \"{quiz_title}\" was received successfully.\n\n"
        f"You don't need to do anything else.\n"
    )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 480px;">
      <p>Hi {to_name or 'there'},</p>
      <p>This confirms your submission for <strong>{quiz_title}</strong> was received successfully.</p>
      <p>You don't need to do anything else.</p>
    </div>
    """
    _send(to_email, subject, text_body, html_body, smtp_config)


def send_custom_email(to_email: str, subject: str, text_body: str, html_body: str | None = None, smtp_config: dict | None = None) -> None:
    """Admin-authored email — used by POST /admin/attempts/send-result-email
    (the Results page's manual/batch "Send Email" action, where the admin
    edits the subject/body themselves before sending, rather than the fixed
    template above). Same SMTP transport and same raise-on-failure contract
    as send_quiz_result_email — callers run this in a threadpool and catch
    per-recipient so one bad address doesn't abort the whole batch.
    """
    _send(to_email, subject, text_body, html_body, smtp_config)


def send_quiz_available_email(
    to_email: str,
    to_name: str,
    quiz_title: str,
    scheduled_start=None,
    scheduled_end=None,
    duration_minutes: int | None = None,
    group_name: str | None = None,
    smtp_config: dict | None = None,
) -> None:
    """Notifies a student that a quiz is now available for them to take.
    Sent from _notify_quiz_available() in app/routers/admin.py, either when
    a quiz first becomes 'ready' (create/update) or when a group is newly
    assigned to an already-published quiz (only that group's members get
    this one, to avoid re-notifying everyone else). Same raise-on-failure
    contract as the other send_* helpers here — caller runs this in a
    threadpool and catches per-recipient so one bad address never blocks
    the rest of the batch.
    """
    if not to_email:
        raise RuntimeError("No recipient email address available")

    subject = f"New test available: \"{quiz_title}\""

    window_line = ""
    if scheduled_start and scheduled_end:
        window_line = f"Available: {scheduled_start:%d %b %Y, %I:%M %p} – {scheduled_end:%d %b %Y, %I:%M %p}\n"
    elif scheduled_start:
        window_line = f"Opens: {scheduled_start:%d %b %Y, %I:%M %p}\n"
    elif scheduled_end:
        window_line = f"Closes: {scheduled_end:%d %b %Y, %I:%M %p}\n"

    duration_line = f"Duration: {duration_minutes} minutes\n" if duration_minutes else ""
    group_line = f"This test was assigned to your group: {group_name}\n" if group_name else ""

    text_body = (
        f"Hi {to_name or 'there'},\n\n"
        f"A new test is available for you to take: \"{quiz_title}\"\n\n"
        f"{window_line}"
        f"{duration_line}"
        f"{group_line}\n"
        f"Log in to your account to take it whenever you're ready.\n"
    )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 480px;">
      <p>Hi {to_name or 'there'},</p>
      <p>A new test is available for you to take: <strong>{quiz_title}</strong></p>
      <table style="border-collapse: collapse; margin: 12px 0;">
        {f'<tr><td style="padding:4px 12px 4px 0; color:#666;">Available</td><td style="padding:4px 0;">{scheduled_start:%d %b %Y, %I:%M %p} – {scheduled_end:%d %b %Y, %I:%M %p}</td></tr>' if scheduled_start and scheduled_end else ''}
        {f'<tr><td style="padding:4px 12px 4px 0; color:#666;">Opens</td><td style="padding:4px 0;">{scheduled_start:%d %b %Y, %I:%M %p}</td></tr>' if scheduled_start and not scheduled_end else ''}
        {f'<tr><td style="padding:4px 12px 4px 0; color:#666;">Closes</td><td style="padding:4px 0;">{scheduled_end:%d %b %Y, %I:%M %p}</td></tr>' if scheduled_end and not scheduled_start else ''}
        {f'<tr><td style="padding:4px 12px 4px 0; color:#666;">Duration</td><td style="padding:4px 0;">{duration_minutes} minutes</td></tr>' if duration_minutes else ''}
        {f'<tr><td style="padding:4px 12px 4px 0; color:#666;">Group</td><td style="padding:4px 0;">{group_name}</td></tr>' if group_name else ''}
      </table>
      <p>Log in to your account to take it whenever you're ready.</p>
    </div>
    """
    _send(to_email, subject, text_body, html_body, smtp_config)


def send_quiz_link_email(
    to_email: str,
    to_name: str,
    quiz_title: str,
    quiz_link: str,
    scheduled_start=None,
    duration_minutes: int | None = None,
    reminder: bool = False,
    smtp_config: dict | None = None,
) -> None:
    """Sends a direct link to take a quiz. Two call sites share this:

    - POST /admin/quizzes/{id}/send-link (app/routers/admin.py) -- an
      admin explicitly selects students and sends the link right now.
    - The 1-hour-before-scheduled_start reminder dispatcher (see
      _reminder_dispatcher in app/main.py) -- automatic, reminder=True
      just changes the subject/wording to "starts soon" framing; the
      link and recipient-resolution logic are identical either way.

    Same raise-on-failure contract as the other send_* helpers here --
    callers run this in a threadpool and catch per-recipient so one bad
    address never blocks the rest of a batch.
    """
    if not to_email:
        raise RuntimeError("No recipient email address available")

    if reminder:
        subject = f"Starting soon: \"{quiz_title}\""
        intro = f"Reminder — \"{quiz_title}\" starts soon. Here's your link:"
    else:
        subject = f"Your test link: \"{quiz_title}\""
        intro = f"Here's your link to take \"{quiz_title}\":"

    start_line = f"Starts: {scheduled_start:%d %b %Y, %I:%M %p}\n" if scheduled_start else ""
    duration_line = f"Duration: {duration_minutes} minutes\n" if duration_minutes else ""

    text_body = (
        f"Hi {to_name or 'there'},\n\n"
        f"{intro}\n\n"
        f"{quiz_link}\n\n"
        f"{start_line}"
        f"{duration_line}\n"
        f"Log in and click the link above whenever you're ready to begin.\n"
    )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 480px;">
      <p>Hi {to_name or 'there'},</p>
      <p>{intro}</p>
      <p style="margin: 16px 0;">
        <a href="{quiz_link}" style="display:inline-block; padding:10px 20px; background:#111827; color:#fff; text-decoration:none; border-radius:6px; font-weight:bold;">Open test link</a>
      </p>
      <table style="border-collapse: collapse; margin: 12px 0;">
        {f'<tr><td style="padding:4px 12px 4px 0; color:#666;">Starts</td><td style="padding:4px 0;">{scheduled_start:%d %b %Y, %I:%M %p}</td></tr>' if scheduled_start else ''}
        {f'<tr><td style="padding:4px 12px 4px 0; color:#666;">Duration</td><td style="padding:4px 0;">{duration_minutes} minutes</td></tr>' if duration_minutes else ''}
      </table>
      <p style="font-size: 0.85em; color: #666;">If the button doesn't work, copy and paste this link: {quiz_link}</p>
    </div>
    """
    _send(to_email, subject, text_body, html_body, smtp_config)


def send_email_verification_otp(
    to_email: str,
    to_name: str,
    otp: str,
    expires_minutes: int,
    smtp_config: dict | None = None,
) -> None:
    """One-time verification code for a brand-new password account -- see
    POST /auth/register and POST /auth/resend-otp in
    app/routers/auth.py. Same raise-on-failure contract as the other
    send_* helpers here; callers there run this in a threadpool and
    treat a failed send as best-effort (the account still exists, the
    student can hit resend-otp again once mail is reachable).
    """
    if not to_email:
        raise RuntimeError("No recipient email address available")

    subject = "Verify your email"
    text_body = (
        f"Hi {to_name or 'there'},\n\n"
        f"Your verification code is: {otp}\n\n"
        f"This code expires in {expires_minutes} minutes. If you didn't request this, "
        f"you can safely ignore this email.\n"
    )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 480px;">
      <p>Hi {to_name or 'there'},</p>
      <p>Your verification code is:</p>
      <p style="font-size: 28px; font-weight: bold; letter-spacing: 4px; margin: 16px 0;">{otp}</p>
      <p style="color:#666;">This code expires in {expires_minutes} minutes. If you didn't request this, you can safely ignore this email.</p>
    </div>
    """
    _send(to_email, subject, text_body, html_body, smtp_config)


def send_account_credentials_email(to_email: str, to_name: str, username: str, password: str, smtp_config: dict | None = None) -> None:
    """Login-credentials email — used by POST /admin/attempts/create-guest-accounts
    (the Results page's "Create Accounts" action, which turns a public-link
    guest attempt into a real account with username=email and a randomly
    generated password). Same raise-on-failure contract as the other send_*
    helpers here — caller runs this in a threadpool and catches per-recipient.
    """
    subject = "Your QuizV3 account has been created"
    text_body = (
        f"Hi {to_name or 'there'},\n\n"
        f"An account has been created for you so you can log back in and view your "
        f"test results any time.\n\n"
        f"  Username: {username}\n"
        f"  Password: {password}\n\n"
        f"We recommend changing your password after your first login (Account > Change password).\n"
    )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 480px;">
      <p>Hi {to_name or 'there'},</p>
      <p>An account has been created for you so you can log back in and view your test results any time.</p>
      <table style="border-collapse: collapse; margin: 12px 0;">
        <tr><td style="padding:4px 12px 4px 0; color:#666;">Username</td>
            <td style="padding:4px 0; font-weight:bold;">{username}</td></tr>
        <tr><td style="padding:4px 12px 4px 0; color:#666;">Password</td>
            <td style="padding:4px 0; font-weight:bold;">{password}</td></tr>
      </table>
      <p>We recommend changing your password after your first login (Account &gt; Change password).</p>
    </div>
    """
    _send(to_email, subject, text_body, html_body, smtp_config)
