"""Envío de correo por SMTP: del sistema (invitaciones, avisos) y de cada usuario."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from .config import settings

log = logging.getLogger("ofiagente.mail")

# Las pruebas reemplazan esta función para capturar correos.
_outbox_hook = None


def _send(host, port, security, username, password, msg: EmailMessage) -> None:
    if _outbox_hook is not None:
        _outbox_hook(msg)
        return
    context = ssl.create_default_context()
    if security == "ssl":
        with smtplib.SMTP_SSL(host, port, context=context, timeout=30) as smtp:
            if username:
                smtp.login(username, password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            if username:
                smtp.login(username, password)
            smtp.send_message(msg)


def system_mail_enabled() -> bool:
    return bool(settings.smtp_host) or _outbox_hook is not None


def send_system(to: str, subject: str, body: str) -> bool:
    """Correo del servicio. Devuelve False si no hay SMTP configurado."""
    if not system_mail_enabled():
        log.warning("SMTP del sistema no configurado; no se envió: %s", subject)
        return False
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid()
    msg.set_content(body)
    try:
        _send(settings.smtp_host, settings.smtp_port, settings.smtp_security,
              settings.smtp_user, settings.smtp_password, msg)
        return True
    except Exception:
        log.exception("Error enviando correo del sistema")
        return False


def send_user_mail(account, password: str, to: list[str], cc: list[str], subject: str,
                   body: str, attachments: list) -> str:
    msg = EmailMessage()
    msg["From"] = formataddr((account.from_name or "", account.from_addr))
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid()
    msg.set_content(body)
    for att in attachments:
        maintype, _, subtype = (att.mime or "application/octet-stream").partition("/")
        msg.add_attachment(att.data, maintype=maintype, subtype=subtype or "octet-stream",
                           filename=att.filename)
    _send(account.smtp_host, account.smtp_port, account.security, account.username, password, msg)
    return msg["Message-ID"]
