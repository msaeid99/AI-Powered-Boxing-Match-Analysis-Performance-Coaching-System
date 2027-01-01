"""Sends emails. Without SMTP settings, every email becomes a file instead, so the
whole flow can be tried without an email account."""

import logging
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from uuid import uuid4

import config

logger = logging.getLogger("bas")
FAKE_INBOX = Path(__file__).resolve().parent / "fake-inbox"


def _send_for_real(message: EmailMessage) -> None:
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as server:
        server.starttls(context=ssl.create_default_context())
        if config.SMTP_USER:
            server.login(config.SMTP_USER, config.SMTP_PASSWORD)
        server.send_message(message)


def send(to: str, subject: str, text: str, reply_to: str | None = None) -> None:
    """Never raises: this runs after the answer was already sent to the user."""
    try:
        if config.SMTP_HOST:
            message = EmailMessage()
            message["From"], message["To"] = config.MAIL_FROM, to
            message["Subject"] = subject
            if reply_to:
                message["Reply-To"] = reply_to
            message.set_content(text)
            _send_for_real(message)
            return
        FAKE_INBOX.mkdir(exist_ok=True)
        name = f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{uuid4().hex[:6]}.txt"
        (FAKE_INBOX / name).write_text(
            f"To: {to}\n"
            + (f"Reply-To: {reply_to}\n" if reply_to else "")
            + f"Subject: {subject}\n\n{text}",
            encoding="utf-8",
        )
        logger.warning("No SMTP_HOST: an email was saved in fake-inbox, not sent")
    except Exception as exc:
        # Only the kind of error: the text could contain an address or a link.
        logger.error("An email could not be sent: %s", type(exc).__name__)
