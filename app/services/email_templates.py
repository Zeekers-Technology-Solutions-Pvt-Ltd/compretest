"""Resolves the actual (subject, text_body, html_body) to send for each of
the exam-lifecycle emails, using an organization's own customized content
if they've set any (see EmailTemplate in app/models/email_template.py),
falling back to the built-in default wording otherwise.

Call sites (app/routers/user.py, app/routers/public.py, app/routers/
admin.py) already resolve the SMTP config to send *through* via
get_org_smtp_config() in app/services/org_email.py -- this is the
matching piece for *what to send*: call render_template() with the
template key and a context dict of the values available at that call
site, then hand the result to email_client.send_custom_email() for
actual delivery. email_client.py's older send_quiz_result_email/
send_submission_ack_email/send_quiz_link_email are superseded by this for
every call site that's been migrated (their hardcoded strings are also
where TEMPLATE_DEFS' default text originated) -- left in place only as
the last-resort content if this module can't be reached for some reason,
and because send_custom_email/send_quiz_available_email/
send_account_credentials_email still use them directly.
"""
from __future__ import annotations

import html as html_module
import re
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.email_template import EmailTemplate


class TemplateDef:
    def __init__(self, label: str, description: str, variables: list[str], default_subject: str, default_html: str):
        self.label = label
        self.description = description
        self.variables = variables
        self.default_subject = default_subject
        self.default_html = default_html


# Every {placeholder} here must be supplied by the corresponding call
# site's context dict (see the docstring above) -- render_template() below
# tolerates a stray/misspelled {placeholder} left in a *custom* admin
# template (renders literally instead of raising) but the DEFAULT strings
# here are only ever filled from a known-complete context, so keep these
# two things in sync if a variable is ever renamed.
TEMPLATE_DEFS: dict[str, TemplateDef] = {
    "quiz_invite": TemplateDef(
        label="Exam invite",
        description="Sent with a direct link to take a quiz -- both the admin's manual \"Send link\" action and the automatic 1-hour-before-start reminder.",
        variables=["to_name", "quiz_title", "quiz_link", "action_label", "intro", "start_line", "duration_line"],
        default_subject="{action_label}: \"{quiz_title}\"",
        default_html=(
            "<div style=\"font-family: Arial, sans-serif; max-width: 480px;\">"
            "<p>Hi {to_name},</p>"
            "<p>{intro}</p>"
            "<p style=\"margin: 16px 0;\">"
            "<a href=\"{quiz_link}\" style=\"display:inline-block; padding:10px 20px; background:#111827; color:#fff; text-decoration:none; border-radius:6px; font-weight:bold;\">Open test link</a>"
            "</p>"
            "<table style=\"border-collapse: collapse; margin: 12px 0;\">{start_line}{duration_line}</table>"
            "<p style=\"font-size: 0.85em; color: #666;\">If the button doesn't work, copy and paste this link: {quiz_link}</p>"
            "</div>"
        ),
    ),
    "submission_ack": TemplateDef(
        label="Exam submitted",
        description="Confirms a submission was received -- no score in it, sent regardless of whether the \"email results\" setting is on for the quiz.",
        variables=["to_name", "quiz_title"],
        default_subject="Submission received: \"{quiz_title}\"",
        default_html=(
            "<div style=\"font-family: Arial, sans-serif; max-width: 480px;\">"
            "<p>Hi {to_name},</p>"
            "<p>This confirms your submission for <strong>{quiz_title}</strong> was received successfully.</p>"
            "<p>You don't need to do anything else.</p>"
            "</div>"
        ),
    ),
    "result": TemplateDef(
        label="Exam result",
        description="Sent after a quiz is scored, only when the admin has turned on \"email results\" for that quiz.",
        variables=["to_name", "quiz_title", "percentage", "obtained_points", "max_points", "passing_percentage", "status_line"],
        default_subject="Your result for \"{quiz_title}\"",
        default_html=(
            "<div style=\"font-family: Arial, sans-serif; max-width: 480px;\">"
            "<p>Hi {to_name},</p>"
            "<p>Here are your results for <strong>{quiz_title}</strong>:</p>"
            "<table style=\"border-collapse: collapse; margin: 12px 0;\">"
            "<tr><td style=\"padding:4px 12px 4px 0; color:#666;\">Score</td>"
            "<td style=\"padding:4px 0; font-weight:bold;\">{obtained_points}/{max_points} ({percentage}%)</td></tr>"
            "<tr><td style=\"padding:4px 12px 4px 0; color:#666;\">Passing mark</td>"
            "<td style=\"padding:4px 0;\">{passing_percentage}%</td></tr>"
            "</table>"
            "<p style=\"font-weight:bold;\">{status_line}</p>"
            "<p>Thanks for taking the test.</p>"
            "</div>"
        ),
    ),
}


class _SafeDict(dict):
    """Used with str.format_map() so a stray/misspelled {placeholder} left
    in a custom admin-authored template renders literally (e.g. still
    shows "{typo}" in the sent email) instead of raising a KeyError and
    silently dropping the whole email -- render_template() is on the
    critical path of every submit/invite send."""
    def __missing__(self, key):
        return "{" + key + "}"


_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_CLOSE_RE = re.compile(r"(?i)</(p|div|tr|table|li|h[1-6])>")
_BR_RE = re.compile(r"(?i)<br\s*/?>")
_WS_RE = re.compile(r"[ \t]+")


def _html_to_text(rendered_html: str) -> str:
    """Best-effort plain-text alternative derived from the admin's (or the
    default) rendered HTML body, since the template editor only exposes
    one body field -- every email is still sent as multipart text+HTML
    (see email_client.py's _send()), just with this as the text part
    rather than a second field for the admin to keep in sync by hand.
    Block-level closing tags become newlines (so e.g. a result table's
    rows land on separate lines instead of running together) and every
    other tag becomes a space rather than being deleted outright, so
    adjacent inline elements never get word-concatenated ("Exam Title"
    not "ExamTitle")."""
    text = _BLOCK_CLOSE_RE.sub("\n", rendered_html)
    text = _BR_RE.sub("\n", text)
    text = _TAG_RE.sub(" ", text)
    text = html_module.unescape(text)
    text = _WS_RE.sub(" ", text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln) + "\n"


def quiz_invite_context(to_name: str | None, quiz_title: str, quiz_link: str, scheduled_start=None, duration_minutes: int | None = None, reminder: bool = False) -> dict:
    """Shared by both quiz_invite call sites (the admin's manual "Send
    link" action and the 1-hour-before-start reminder dispatcher -- see
    app/routers/admin.py) so the two default-subject/intro variants they
    produce (reminder vs not) stay in exactly one place instead of drifting
    out of sync. Mirrors the original send_quiz_link_email() wording in
    app/core/email_client.py, which is where this text originated."""
    action_label = "Starting soon" if reminder else "Your test link"
    intro = (
        f"Reminder — \"{quiz_title}\" starts soon. Here's your link:" if reminder
        else f"Here's your link to take \"{quiz_title}\":"
    )
    start_line = (
        f'<tr><td style="padding:4px 12px 4px 0; color:#666;">Starts</td>'
        f'<td style="padding:4px 0;">{scheduled_start:%d %b %Y, %I:%M %p}</td></tr>'
    ) if scheduled_start else ""
    duration_line = (
        f'<tr><td style="padding:4px 12px 4px 0; color:#666;">Duration</td>'
        f'<td style="padding:4px 0;">{duration_minutes} minutes</td></tr>'
    ) if duration_minutes else ""
    return {
        "to_name": to_name or "there", "quiz_title": quiz_title, "quiz_link": quiz_link,
        "action_label": action_label, "intro": intro,
        "start_line": start_line, "duration_line": duration_line,
    }


def result_context(to_name: str | None, quiz_title: str, percentage: float, obtained_points: float, max_points: float, passing_percentage: float, passed: bool | None) -> dict:
    """Shared by every "result" call site (app/routers/user.py,
    app/routers/public.py, app/routers/admin.py's manual-grading path) --
    keeps the passed/None -> status_line wording in one place. Only used
    when quiz.show_results is True; the minimal no-score confirmation sent
    when it's False deliberately bypasses the customizable template
    entirely (see the callers) so an org's own "result" customization can
    never leak a score the admin explicitly chose to hide."""
    status_line = ""
    if passed is not None:
        status_line = "You PASSED this test." if passed else "You did not meet the passing mark."
    return {
        "to_name": to_name or "there", "quiz_title": quiz_title,
        "percentage": percentage, "obtained_points": obtained_points, "max_points": max_points,
        "passing_percentage": passing_percentage, "status_line": status_line,
    }


async def get_org_template_row(db: AsyncSession, organization_id: int, template_key: str) -> EmailTemplate | None:
    return (await db.execute(
        select(EmailTemplate).where(
            EmailTemplate.organization_id == organization_id,
            EmailTemplate.template_key == template_key,
        )
    )).scalar_one_or_none()


async def get_org_templates(db: AsyncSession, organization_id: int) -> dict[str, EmailTemplate]:
    rows = (await db.execute(
        select(EmailTemplate).where(EmailTemplate.organization_id == organization_id)
    )).scalars().all()
    return {row.template_key: row for row in rows}


def render_default(template_key: str, context: dict) -> tuple[str, str, str]:
    """Renders TEMPLATE_DEFS' built-in wording for template_key -- used by
    render_template() below when an org has no (or a disabled/blank)
    customization, and directly by the admin UI to show a live preview of
    "what you'd get without any customization" next to the editor."""
    tpl = TEMPLATE_DEFS[template_key]
    safe_ctx = _SafeDict(context)
    subject = tpl.default_subject.format_map(safe_ctx)
    body_html = tpl.default_html.format_map(safe_ctx)
    return subject, _html_to_text(body_html), body_html


async def render_template(db: AsyncSession, organization_id: int | None, template_key: str, context: dict) -> tuple[str, str, str]:
    """Returns (subject, text_body, html_body) ready for
    email_client.send_custom_email(). Field-by-field fallback, same
    philosophy as get_org_smtp_config() in app/services/org_email.py: an
    org can customize just the subject and leave the body on the default
    (or vice versa) rather than an all-or-nothing override. A brand-new
    organization_id (None, or no row, or a disabled row) is identical to
    the platform default."""
    tpl = TEMPLATE_DEFS[template_key]
    custom = await get_org_template_row(db, organization_id, template_key) if organization_id is not None else None

    subject_tpl = tpl.default_subject
    html_tpl = tpl.default_html
    if custom and custom.enabled:
        if custom.subject:
            subject_tpl = custom.subject
        if custom.body_html:
            html_tpl = custom.body_html

    safe_ctx = _SafeDict(context)
    subject = subject_tpl.format_map(safe_ctx)
    body_html = html_tpl.format_map(safe_ctx)
    return subject, _html_to_text(body_html), body_html
