"""Minimal SMTP sender. Does nothing unless SMTP_HOST and SMTP_FROM are configured."""

from __future__ import annotations

import logging
import os
import smtplib
import threading
from email.message import EmailMessage

from app.config import get_settings

logger = logging.getLogger(__name__)


def email_enabled() -> bool:
    settings = get_settings()
    return bool(settings.SMTP_HOST and settings.SMTP_FROM)


def send_email(to: str, subject: str, body: str) -> bool:
    """Send a plain-text email. Returns False (and never raises) when it was not sent."""
    settings = get_settings()
    if not email_enabled():
        if settings.APP_ENV.strip().lower() != "production":
            # Local development only: lets a developer follow the link without a mail server.
            logger.warning("Email not configured; would have sent to %s:\n%s\n%s", to, subject, body)
        else:
            logger.error("Email not configured; message %r to a merchant was not sent", subject)
        return False

    message = EmailMessage()
    message["From"] = settings.SMTP_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
            if settings.SMTP_STARTTLS:
                smtp.starttls()
            if settings.SMTP_USERNAME:
                smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
            smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException):
        logger.exception("Failed to send %r email", subject)
        return False


def queue_email(to: str, subject: str, body: str) -> None:
    """Send without making the request wait on the mail server (inline under tests)."""
    if os.getenv("TESTING"):
        send_email(to, subject, body)
        return
    threading.Thread(target=send_email, args=(to, subject, body), daemon=True).start()
