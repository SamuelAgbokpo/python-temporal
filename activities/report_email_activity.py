import os
from datetime import datetime, timezone
from pathlib import Path

from temporalio import activity

from services.notification_service import NotificationService


def _split_emails(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [email.strip() for email in raw.split(",") if email.strip()]


def _dedupe_emails(emails: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for email in emails:
        lowered = email.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        deduped.append(email)
    return deduped


def _get_report_recipients(report_type: str) -> list[str]:
    report_key_map = {
        "growth": ["GROWTH_REPORT_TO_EMAILS", "WEEKLY_REPORT_ZOHO_TO_EMAILS"],
        "operations": ["OPERATIONS_REPORT_TO_EMAILS", "OPERATION_REPORT_TO_EMAILS"],
        "customer_service": ["CUSTOMER_SERVICE_REPORT_TO_EMAILS", "CUSTOMER_SUPPORT_REPORT_TO_EMAILS"],
    }
    keys = report_key_map.get(report_type.strip().lower(), [])

    recipients: list[str] = []
    for key in keys:
        recipients.extend(_split_emails(os.getenv(key)))

    recipients.extend(_split_emails(os.getenv("REPORTS_ME_EMAIL")))
    return _dedupe_emails(recipients)


def _log_recipient_resolution(report_type: str) -> None:
    report_key_map = {
        "growth": ["GROWTH_REPORT_TO_EMAILS", "WEEKLY_REPORT_ZOHO_TO_EMAILS"],
        "operations": ["OPERATIONS_REPORT_TO_EMAILS", "OPERATION_REPORT_TO_EMAILS"],
        "customer_service": ["CUSTOMER_SERVICE_REPORT_TO_EMAILS", "CUSTOMER_SUPPORT_REPORT_TO_EMAILS"],
    }
    keys = report_key_map.get(report_type.strip().lower(), [])

    for key in keys:
        raw = os.getenv(key)
        parsed = _split_emails(raw)
        activity.logger.info("Recipient source %s raw=%r parsed=%s", key, raw, parsed)

    shared_raw = os.getenv("REPORTS_ME_EMAIL")
    shared_parsed = _split_emails(shared_raw)
    activity.logger.info("Recipient source REPORTS_ME_EMAIL raw=%r parsed=%s", shared_raw, shared_parsed)


def _attachment_from_file(path: Path, content_type: str) -> tuple[str, bytes, str] | None:
    if not path.exists() or not path.is_file():
        return None
    return (path.name, path.read_bytes(), content_type)


def _build_report_attachments(report_type: str, pptx_path: Path) -> list[tuple[str, bytes, str]]:
    attachments: list[tuple[str, bytes, str]] = []

    pptx_attachment = _attachment_from_file(
        pptx_path,
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )
    if pptx_attachment is not None:
        attachments.append(pptx_attachment)

    # The customer-service deck includes CSV links that are local-path based;
    # attach the CSV files directly so recipients can open them from the email.
    if report_type == "customer_service":
        csv_names = [
            "outstanding_kyc_last_week.csv",
            "outstanding_kyc_this_week.csv",
            "migrated_merchants_last_week.csv",
            "migrated_merchants_this_week.csv",
        ]
        for csv_name in csv_names:
            csv_path = pptx_path.parent / csv_name
            csv_attachment = _attachment_from_file(csv_path, "text/csv")
            if csv_attachment is not None:
                attachments.append(csv_attachment)

    return attachments


@activity.defn(name="send_generated_report_email")
def send_generated_report_email(report_type: str, pptx_path: str) -> bool:
    report_type_normalized = report_type.strip().lower()
    report_name_map = {
        "growth": "Growth",
        "operations": "Operations",
        "customer_service": "Customer Service",
    }
    report_name = report_name_map.get(report_type_normalized, report_type_normalized.title())

    path = Path(pptx_path)
    if not path.exists() or not path.is_file():
        activity.logger.error("Report file does not exist: %s", pptx_path)
        return False

    _log_recipient_resolution(report_type_normalized)
    to_emails = _get_report_recipients(report_type_normalized)
    if not to_emails:
        activity.logger.error("No recipients configured for report type '%s'", report_type_normalized)
        return False

    activity.logger.info("Preparing to send %s report to recipients: %s", report_name, to_emails)
    generated_at = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    subject = f"{report_name} Weekly Report PPTX"
    body = "\n".join(
        [
            "Hello Team,",
            "",
            f"Please find attached the {report_name.lower()} report presentation.",
            "",
            f"Generated at: {generated_at}",
        ]
    )

    attachments = _build_report_attachments(report_type_normalized, path)
    if not attachments:
        activity.logger.error("No report attachments available for '%s'", path)
        return False

    extra_csv_note = ""
    if report_type_normalized == "customer_service" and len(attachments) > 1:
        extra_csv_note = "\nAttached CSV files are included for direct access."

    body = f"{body}{extra_csv_note}"

    service = NotificationService.from_env()
    service.send_email(
        subject=subject,
        body=body,
        to_emails=to_emails,
        attachments=attachments,
    )

    activity.logger.info("Sent %s report to: %s", report_name, ", ".join(to_emails))
    return True