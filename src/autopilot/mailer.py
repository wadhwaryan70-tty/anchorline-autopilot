"""SMTP send. The ONLY recipient is REPORT_TO from the environment; there is no parameter for another address."""
from __future__ import annotations
import os, smtplib, ssl
from email.message import EmailMessage
from . import log


class NoRecipient(RuntimeError):
    pass


def send(subject: str, text: str, html: str | None = None, *, dry_run: bool = False) -> dict:
    to = os.environ.get("REPORT_TO", "").strip()
    sender = os.environ.get("BOT_GMAIL_ADDRESS", "").strip()
    if not to or "@" not in to or "," in to or ";" in to:
        raise NoRecipient("REPORT_TO unset or invalid: refusing to send")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    if dry_run:
        log.append("email_sent", {"subject": subject, "dry_run": True})
        return {"dry_run": True}
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30) as s:
        s.login(sender, os.environ["BOT_GMAIL_APP_PASSWORD"])
        s.send_message(msg, to_addrs=[to])
    log.append("email_sent", {"subject": subject})
    return {"sent": True}
