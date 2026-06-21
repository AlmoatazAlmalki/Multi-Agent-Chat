"""Email notifications. Records an `email_notifications` row for each trigger and sends via SMTP only
when configured (in a worker thread, never blocking the event loop). `trigger` and `status` use the
schema enums exactly. SMTP creds are env-only.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

from ..config import settings
from ..models import AuditLog, Conversation, EmailNotification, Project, User

log = logging.getLogger("integrations.email")

# Valid email_trigger enum values (kept here so callers fail fast on a typo).
TRIGGERS = {"task_finished", "project_completed", "bug_detected", "github_push_succeeded"}
# Only high-signal triggers are actually emailed; `task_finished` fires per agent turn, so it is
# recorded (queued) for audit/in-app but never SMTP-sent — otherwise one message = ~7 emails.
SEND_TRIGGERS = {"project_completed", "bug_detected", "github_push_succeeded"}


def _send_smtp(recipient: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
        if settings.smtp_starttls:
            s.starttls()
        if settings.smtp_user:
            s.login(settings.smtp_user, settings.smtp_password)
        s.send_message(msg)


async def notify(session, conv: Conversation, trigger: str, subject: str, body: str) -> EmailNotification:
    assert trigger in TRIGGERS, f"unknown email trigger: {trigger}"
    project = await session.get(Project, conv.project_id)
    owner = await session.get(User, project.owner_id) if project else None
    recipient = owner.email if owner else "unknown@example.com"

    notif = EmailNotification(project_id=conv.project_id, trigger=trigger, recipient=recipient,
                              subject=subject, body=body, status="queued")
    session.add(notif)

    sent = False
    error: str | None = None
    if settings.smtp_host and trigger in SEND_TRIGGERS:
        try:
            await asyncio.to_thread(_send_smtp, recipient, subject, body)
            notif.status = "sent"
            notif.sent_at = datetime.now(timezone.utc)
            sent = True
        except Exception as exc:  # noqa: BLE001
            notif.status = "failed"
            notif.error = str(exc)
            error = str(exc)
            log.exception("smtp send failed")

    session.add(AuditLog(project_id=conv.project_id, actor="system",
                         action="email.send" if sent else "email.queue", entity_type="email",
                         payload={"trigger": trigger, "recipient": recipient, "status": notif.status, "error": error}))
    await session.flush()
    return notif
