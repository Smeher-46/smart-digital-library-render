"""Pluggable mail delivery for password-reset e-mails.

Three implementations, selected by environment (see ``app.core.config``):

- ``SmtpMailer`` — production. Selected with ``MAILER=smtp`` (or when
  ``SMTP_HOST`` is set). Credentials come from the environment only.
- ``ConsoleMailer`` — local development ONLY. Selected only when explicitly
  requested via ``MAILER=console`` or ``PASSWORD_RESET_DEV_CONSOLE=true``.
  It logs the reset token to the server console so a developer can complete
  the flow without a mail server. Never enable it in production.
- ``NullMailer`` — nothing configured. Logs a warning (without the token)
  and sends nothing; the API still answers generically.

The reset token is never returned in an API response, whichever mailer is
active. Tests capture tokens by overriding the ``get_mailer`` dependency
with an ``InMemoryMailer``.
"""
import logging
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol
from urllib.parse import quote

from app.core.config import Settings, settings

logger = logging.getLogger(__name__)


@dataclass
class SentMessage:
    to: str
    subject: str
    body: str
    # Plaintext reset token, kept only in memory for dev/test mailers.
    reset_token: str


class Mailer(Protocol):
    def send_password_reset(self, email: str, token: str) -> None:
        """Deliver a password-reset token to ``email``."""
        ...


def _reset_body(token: str, link_base: str) -> str:
    if link_base:
        separator = "&" if "?" in link_base else "?"
        link = f"{link_base}{separator}token={quote(token)}"
        action = f"Open this link to choose a new password:\n\n{link}\n"
    else:
        action = (
            "Enter this code in the Smart Digital Library app to choose a "
            f"new password:\n\n{token}\n"
        )
    return (
        "Hello,\n\n"
        "We received a request to reset the password for your Smart "
        "Digital Library account.\n\n"
        f"{action}\n"
        "The code expires soon and can be used only once. If you did not "
        "request a password reset, you can ignore this e-mail; your "
        "password will not change.\n"
    )


class ConsoleMailer:
    """Development-only mailer: logs the reset token to the server console."""

    def __init__(self, link_base: str = "") -> None:
        self.link_base = link_base
        self.outbox: list[SentMessage] = []

    def send_password_reset(self, email: str, token: str) -> None:
        body = _reset_body(token, self.link_base)
        self.outbox.append(SentMessage(
            to=email, subject="Reset your Smart Digital Library password",
            body=body, reset_token=token))
        # Deliberately loud: this must never run in production.
        logger.warning(
            "DEV CONSOLE MAILER (local development only): password reset "
            "for %s\n%s", email, body)


class InMemoryMailer:
    """Captures messages in memory; for tests. Sends nothing anywhere."""

    def __init__(self, link_base: str = "") -> None:
        self.link_base = link_base
        self.outbox: list[SentMessage] = []

    def send_password_reset(self, email: str, token: str) -> None:
        self.outbox.append(SentMessage(
            to=email, subject="Reset your Smart Digital Library password",
            body=_reset_body(token, self.link_base), reset_token=token))


class NullMailer:
    """No mailer configured: warn (without the token) and drop the message."""

    def send_password_reset(self, email: str, token: str) -> None:
        logger.warning(
            "Password reset requested but no mailer is configured "
            "(set MAILER=smtp with SMTP_* settings, or MAILER=console for "
            "local development). No e-mail was sent.")


class SmtpMailer:
    """Production mailer using SMTP with optional STARTTLS."""

    def __init__(self, config: Settings) -> None:
        self.config = config

    def send_password_reset(self, email: str, token: str) -> None:
        config = self.config
        message = EmailMessage()
        message["Subject"] = "Reset your Smart Digital Library password"
        message["From"] = config.smtp_from or config.smtp_username
        message["To"] = email
        message.set_content(_reset_body(token, config.password_reset_link_base))
        with smtplib.SMTP(config.smtp_host, config.smtp_port,
                          timeout=config.smtp_timeout_seconds) as smtp:
            if config.smtp_use_tls:
                smtp.starttls()
            if config.smtp_username:
                smtp.login(config.smtp_username, config.smtp_password)
            smtp.send_message(message)


# Singleton so the dev console outbox is inspectable while the server runs.
_console_mailer = ConsoleMailer()


def get_mailer() -> Mailer:
    """FastAPI dependency returning the configured mailer.

    The console mailer requires an explicit opt-in; it is never selected
    merely because SMTP is unconfigured.
    """
    mode = (settings.mailer or "").strip().lower()
    if mode == "console" or settings.password_reset_dev_console:
        _console_mailer.link_base = settings.password_reset_link_base
        return _console_mailer
    if mode == "smtp" or (mode == "" and settings.smtp_host):
        return SmtpMailer(settings)
    if mode:
        logger.warning("Unknown MAILER value %r; no e-mail will be sent.", mode)
    return NullMailer()
