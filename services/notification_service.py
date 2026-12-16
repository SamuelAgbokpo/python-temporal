from __future__ import annotations

import logging
import os
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Iterable, List, Tuple

import boto3
import requests

logger = logging.getLogger(__name__)

Attachment = Tuple[str, bytes, str]
logger = logging.getLogger("notification_service")


@dataclass
class NotificationService:
    provider: str = "smtp"

    smtp_host: str | None = None
    smtp_port: int = 465
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None

    ses_region: str | None = None
    ses_from: str | None = None

    @classmethod
    def from_env(cls) -> "NotificationService":
        provider = os.getenv("NOTIFY_EMAIL_PROVIDER", "smtp").strip().lower()

        smtp_host = os.getenv("NOTIFY_SMTP_HOST") or os.getenv(
            "WEEKLY_REPORT_ZOHO_SMTP_HOST", "smtp.zoho.com"
        )
        smtp_port_raw = os.getenv("NOTIFY_SMTP_PORT") or os.getenv(
            "WEEKLY_REPORT_ZOHO_SMTP_PORT", "465"
        )
        smtp_user = os.getenv("NOTIFY_SMTP_USER") or os.getenv("WEEKLY_REPORT_ZOHO_EMAIL")
        smtp_password = os.getenv("NOTIFY_SMTP_PASSWORD") or os.getenv(
            "WEEKLY_REPORT_ZOHO_APP_PASSWORD"
        )
        smtp_from = os.getenv("NOTIFY_SMTP_FROM") or smtp_user

        try:
            smtp_port = int(smtp_port_raw)
        except ValueError:
            smtp_port = 465

        ses_region = os.getenv("NOTIFY_SES_REGION") or os.getenv("AWS_REGION")
        ses_from = os.getenv("NOTIFY_SES_FROM")

        return cls(
            provider=provider,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_user=smtp_user,
            smtp_password=smtp_password,
            smtp_from=smtp_from,
            ses_region=ses_region,
            ses_from=ses_from,
        )

    def send_email(
        self,
        subject: str,
        body: str,
        to_emails: Iterable[str],
        attachments: List[Attachment] | None = None,
        cc_emails: Iterable[str] | None = None,
    ) -> None:
        provider = self.provider
        if provider == "ses":
            self._send_via_ses(subject, body, list(to_emails), list(cc_emails or []), attachments or [])
            return
        self._send_via_smtp(subject, body, list(to_emails), list(cc_emails or []), attachments or [])

    def _build_message(
        self,
        subject: str,
        body: str,
        from_email: str,
        to_emails: list[str],
        cc_emails: list[str],
        attachments: List[Attachment],
    ) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = from_email
        msg["To"] = ", ".join(to_emails)
        if cc_emails:
            msg["Cc"] = ", ".join(cc_emails)
        msg["Subject"] = subject
        msg.set_content(body)

        for attachment in attachments:
            filename, content_bytes, content_type = attachment
            maintype, subtype = content_type.split("/", 1)
            msg.add_attachment(
                content_bytes,
                maintype=maintype,
                subtype=subtype,
                filename=filename,
            )
        return msg

    def _send_via_smtp(
        self,
        subject: str,
        body: str,
        to_emails: list[str],
        cc_emails: list[str],
        attachments: List[Attachment],
    ) -> None:
        if not self.smtp_user or not self.smtp_password:
            raise ValueError("SMTP credentials are not configured.")
        from_email = self.smtp_from or self.smtp_user
        if not from_email:
            raise ValueError("SMTP from address is not configured.")

        all_recipients = [email for email in (to_emails + cc_emails) if email]
        if not all_recipients:
            raise ValueError("No recipients were provided for SMTP send.")

        msg = self._build_message(subject, body, from_email, to_emails, cc_emails, attachments)

        with smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, timeout=30) as smtp:
            smtp.login(self.smtp_user, self.smtp_password)
            refused = smtp.sendmail(from_email, all_recipients, msg.as_string())

        if refused:
            logger.error("SMTP refused recipients: %s", refused)
            refused_emails = ", ".join(refused.keys())
            raise RuntimeError(f"SMTP refused recipients: {refused_emails}")

        logger.info("SMTP email sent successfully to %d recipients", len(all_recipients))

    def _send_via_ses(
        self,
        subject: str,
        body: str,
        to_emails: list[str],
        cc_emails: list[str],
        attachments: List[Attachment],
    ) -> None:
        from_email = self.ses_from
        if not from_email:
            raise ValueError("SES from address is not configured.")

        msg = self._build_message(subject, body, from_email, to_emails, cc_emails, attachments)
        region = self.ses_region or "us-east-1"
        ses = boto3.client("ses", region_name=region)
        ses.send_raw_email(
            Source=from_email,
            Destinations=to_emails + cc_emails,
            RawMessage={"Data": msg.as_bytes()},
        )

    def send_slack_webhook(self, webhook_url: str, message: str) -> bool:
        """Send a message to a Slack webhook URL."""
        try:
            response = requests.post(
                webhook_url,
                json={"text": message},
                timeout=30,
            )
            if response.status_code == 200:
                logger.info("Message sent to Slack webhook successfully")
                return True
            else:
                logger.error(
                    "Failed to send Slack webhook message",
                    extra={"status_code": response.status_code, "response": response.text},
                )
                return False
        except Exception as exc:
            logger.error("Error sending Slack webhook message: %s", exc, exc_info=True)
            return False
