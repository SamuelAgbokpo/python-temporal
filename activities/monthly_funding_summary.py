from __future__ import annotations

import asyncio
import logging
import os
import smtplib
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiomysql
import psycopg2
from dotenv import load_dotenv
from temporalio import activity

load_dotenv()

logger = logging.getLogger(__name__)

DB_CONNECT_TIMEOUT_SECONDS = int(
    os.getenv("MONTHLY_SUMMARY_DB_CONNECT_TIMEOUT_SECONDS", "60")
)
DB_QUERY_TIMEOUT_SECONDS = int(
    os.getenv("MONTHLY_SUMMARY_DB_QUERY_TIMEOUT_SECONDS", "300")
)


def _progress(message: str) -> None:
    logger.info(message)
    print(message, flush=True)


def _lagos_tz():
    try:
        return ZoneInfo("Africa/Lagos")
    except ZoneInfoNotFoundError:
        # Fallback for environments without IANA tzdata (common on some Windows setups)
        return timezone(timedelta(hours=1))


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is not set")
    return value


def _db_config(prefix: str) -> dict:
    host_or_url = _require_env(f"{prefix}HOST")
    if "://" in host_or_url:
        parsed = urlparse(host_or_url)
        if parsed.scheme in ("mysql", "mariadb"):
            driver = "mysql"
        elif parsed.scheme in ("postgres", "postgresql"):
            driver = "postgres"
        else:
            raise RuntimeError(
                f"Unsupported DB URL scheme for {prefix}HOST: {parsed.scheme}"
            )
        db_name = parsed.path.lstrip("/")
        if not db_name:
            raise RuntimeError(f"Database name missing in {prefix}HOST URL")
        return {
            "host": parsed.hostname,
            "user": unquote(parsed.username or ""),
            "password": unquote(parsed.password or ""),
            "db": db_name,
            "port": int(parsed.port or 3306),
            "driver": driver,
        }

    return {
        "host": host_or_url,
        "user": _require_env(f"{prefix}USER"),
        "password": _require_env(f"{prefix}PASSWORD"),
        "db": _require_env(f"{prefix}NAME"),
        "port": int(os.getenv(f"{prefix}PORT", "3306")),
        "driver": "mysql",
    }


def _wallet_db_config() -> dict:
    # Wallet source is PostgreSQL only.
    return {
        "host": _require_env("MONTHLY_SUMMARY_WALLET_DB_HOST"),
        "user": _require_env("MONTHLY_SUMMARY_WALLET_DB_USER"),
        "password": _require_env("MONTHLY_SUMMARY_WALLET_DB_PASSWORD"),
        "db": _require_env("MONTHLY_SUMMARY_WALLET_DB_NAME"),
        "port": int(os.getenv("MONTHLY_SUMMARY_WALLET_DB_PORT", "5432")),
    }


async def _connect(prefix: str):
    cfg = _db_config(prefix)
    if cfg.get("driver") != "mysql":
        raise RuntimeError(f"{prefix} is configured as non-MySQL driver")
    _progress(f"[DB] Connecting to {prefix} host={cfg['host']} port={cfg['port']} db={cfg['db']}")
    return await aiomysql.connect(
        host=cfg["host"],
        user=cfg["user"],
        password=cfg["password"],
        db=cfg["db"],
        port=cfg["port"],
        connect_timeout=DB_CONNECT_TIMEOUT_SECONDS,
        autocommit=True,
    )


def _to_decimal(value) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


def _to_int(value) -> int:
    if value is None:
        return 0
    return int(value)


def _decimal_to_string(value: Decimal) -> str:
    return format(value, "f")


def _format_amount(amount: str | Decimal) -> str:
    as_decimal = _to_decimal(amount)
    return f"{as_decimal:,.2f}"


def _window(reference_date: str | None) -> tuple[str, str, str]:
    tz = _lagos_tz()
    if reference_date:
        anchor = datetime.fromisoformat(reference_date)
        if anchor.tzinfo is None:
            anchor = anchor.replace(tzinfo=tz)
        else:
            anchor = anchor.astimezone(tz)
    else:
        anchor = datetime.now(tz)

    current_month_start = anchor.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if current_month_start.month == 1:
        previous_month_start = current_month_start.replace(
            year=current_month_start.year - 1, month=12
        )
    else:
        previous_month_start = current_month_start.replace(month=current_month_start.month - 1)

    start = previous_month_start.strftime("%Y-%m-%d %H:%M:%S")
    end = current_month_start.strftime("%Y-%m-%d %H:%M:%S")
    report_month = previous_month_start.strftime("%Y-%m")
    return start, end, report_month


async def _fetch_one(
    conn,
    query: str,
    params: tuple | list = (),
    query_name: str = "query",
):
    _progress(f"[QUERY] START {query_name}")
    started = time.perf_counter()
    async with conn.cursor() as cur:
        await asyncio.wait_for(
            cur.execute(query, params),
            timeout=DB_QUERY_TIMEOUT_SECONDS,
        )
        row = await asyncio.wait_for(
            cur.fetchone(),
            timeout=DB_QUERY_TIMEOUT_SECONDS,
        )
    elapsed = time.perf_counter() - started
    _progress(f"[QUERY] END {query_name} ({elapsed:.2f}s)")
    return row


def _fetch_migrated_wallet_accounts_postgres_sync(cfg: dict) -> list[str]:
    _progress(
        f"[DB] Connecting to WALLET_DB_ (postgres) host={cfg['host']} port={cfg['port']} db={cfg['db']}"
    )
    conn = psycopg2.connect(
        host=cfg["host"],
        user=cfg["user"],
        password=cfg["password"],
        dbname=cfg["db"],
        port=cfg["port"],
        connect_timeout=DB_CONNECT_TIMEOUT_SECONDS,
        options=f"-c statement_timeout={DB_QUERY_TIMEOUT_SECONDS * 1000}",
    )
    try:
        _progress("[QUERY] START wallet.migrated_accounts (postgres)")
        started = time.perf_counter()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT b.account_no
                FROM wallet w
                JOIN bank_accounts b ON w.id = b.wallet_id
                WHERE w.legacy_id IS NOT NULL
                  AND b.account_no LIKE '555%';
                """
            )
            rows = cur.fetchall()
        result = [row[0].strip() for row in rows if row and row[0]]
        elapsed = time.perf_counter() - started
        _progress(
            f"[QUERY] END wallet.migrated_accounts (postgres) ({elapsed:.2f}s) rows={len(result)}"
        )
        return result
    finally:
        conn.close()


async def _fetch_migrated_wallet_accounts(prefix: str = "WALLET_DB_") -> list[str]:
    _ = prefix  # kept for compatibility with existing callsites
    cfg = _wallet_db_config()
    return await asyncio.to_thread(_fetch_migrated_wallet_accounts_postgres_sync, cfg)


def _build_not_in_clauses(column: str, values: list[str], chunk_size: int = 1000) -> tuple[str, list]:
    if not values:
        return "", []

    clauses: list[str] = []
    params: list[str] = []
    for i in range(0, len(values), chunk_size):
        chunk = values[i : i + chunk_size]
        placeholders = ", ".join(["%s"] * len(chunk))
        clauses.append(f"{column} NOT IN ({placeholders})")
        params.extend(chunk)
    return " AND " + " AND ".join(clauses), params


async def _fetch_payment_attempt_metrics(
    conn,
    table: str,
    start: str,
    end: str,
    excluded_accounts: list[str],
) -> tuple[int, Decimal]:
    _progress(f"[STEP] Running payment attempt metrics on {table}")
    client_id = os.getenv(
        "MONTHLY_SUMMARY_MADOBI_PAYMENT_CLIENT_ID",
        "cid_098f6bcd4621d373cade4e832627b4f6_098f6bcd4621d373cade4e832627b4f6_098f6bcd4621d373cade4e832627b4f6",
    )
    not_in_sql, not_in_params = _build_not_in_clauses("CardDetails", excluded_accounts)
    query = f"""
        SELECT COUNT(PaymentAmount), COALESCE(SUM(PaymentAmount), 0)
        FROM {table}
        WHERE ClientId = %s
          AND PaymentMethod = 'Adept'
          AND CardDetails LIKE %s
          AND PaymentStartTime >= %s
          AND PaymentStartTime < %s
          {not_in_sql};
    """
    params = [client_id, "%555%", start, end, *not_in_params]
    row = await _fetch_one(conn, query, params, query_name=f"{table}.payment_attempt_metrics")
    return _to_int(row[0]), _to_decimal(row[1])


@activity.defn
async def generate_monthly_funding_summary(reference_date: str | None = None) -> dict:
    start, end, report_month = _window(reference_date)
    generated_at = datetime.now(_lagos_tz()).isoformat()
    _progress(
        "[ACTIVITY] generate_monthly_funding_summary started "
        f"reference_date={reference_date} report_month={report_month} window=[{start}, {end})"
    )

    main_conn = await _connect("MONTHLY_SUMMARY_MAIN_DB_")
    payment_prod_conn = await _connect("MONTHLY_SUMMARY_PAYMENT_PROD_DB_")
    payment_staging_conn = await _connect("MONTHLY_SUMMARY_PAYMENT_STAGING_DB_")

    try:
        # Adept metrics
        _progress("[STEP] Adept metrics")
        adept_sum_row = await _fetch_one(
            main_conn,
            """
            SELECT COALESCE(SUM(amount), 0)
            FROM adept_paymentitems
            WHERE time_stamp >= %s
              AND time_stamp < %s;
            """,
            (start, end),
            query_name="main.adept.sum",
        )
        adept_count_row = await _fetch_one(
            main_conn,
            """
            SELECT COUNT(itemid)
            FROM adept_paymentitems
            WHERE time_stamp >= %s
              AND time_stamp < %s;
            """,
            (start, end),
            query_name="main.adept.count",
        )

        adept_amount = _to_decimal(adept_sum_row[0])
        adept_count = _to_int(adept_count_row[0])

        # Monnify topups in wallet
        _progress("[STEP] Monnify metrics")
        monnify_sum_row = await _fetch_one(
            main_conn,
            """
            SELECT COALESCE(SUM(amount), 0)
            FROM wallet_transactionitems
            WHERE category = 'Credit'
              AND related_transaction LIKE %s
              AND time_stamp >= %s
              AND time_stamp < %s;
            """,
            ("%MNFY%", start, end),
            query_name="main.monnify.sum",
        )
        monnify_count_row = await _fetch_one(
            main_conn,
            """
            SELECT COUNT(itemid)
            FROM wallet_transactionitems
            WHERE category = 'Credit'
              AND related_transaction LIKE %s
              AND time_stamp >= %s
              AND time_stamp < %s;
            """,
            ("%MNFY%", start, end),
            query_name="main.monnify.count",
        )

        monnify_amount = _to_decimal(monnify_sum_row[0])
        monnify_count = _to_int(monnify_count_row[0])

        # Accelerate payments: legacy/main + payment(prod) + payment(staging)
        _progress("[STEP] Accelerate metrics")
        accelerate_main_count_row = await _fetch_one(
            main_conn,
            """
            SELECT COUNT(itemid)
            FROM collections_transactionitems
            WHERE status = 'Fulfilled'
              AND time_stamp >= %s
              AND time_stamp < %s;
            """,
            (start, end),
            query_name="main.accelerate.count",
        )
        accelerate_main_sum_row = await _fetch_one(
            main_conn,
            """
            SELECT COALESCE(SUM(amount), 0)
            FROM collections_transactionitems
            WHERE status = 'Fulfilled'
              AND time_stamp >= %s
              AND time_stamp < %s;
            """,
            (start, end),
            query_name="main.accelerate.sum",
        )

        accelerate_prod_count_row = await _fetch_one(
            payment_prod_conn,
            """
            SELECT COUNT(links.Amount)
            FROM CollectionPayerInfo links
            JOIN CardTransactions ord ON links.orderid = ord.orderid
            WHERE ord.transactionstate = 'completed'
              AND ord.inittime >= %s
              AND ord.inittime < %s;
            """,
            (start, end),
            query_name="prod.accelerate.count",
        )
        accelerate_prod_sum_row = await _fetch_one(
            payment_prod_conn,
            """
            SELECT COALESCE(SUM(links.Amount), 0)
            FROM CollectionPayerInfo links
            JOIN CardTransactions ord ON links.orderid = ord.orderid
            WHERE ord.transactionstate = 'completed'
              AND ord.inittime >= %s
              AND ord.inittime < %s;
            """,
            (start, end),
            query_name="prod.accelerate.sum",
        )

        accelerate_staging_count_row = await _fetch_one(
            payment_staging_conn,
            """
            SELECT COUNT(links.Amount)
            FROM CollectionPayerInfo links
            JOIN CardTransactions ord ON links.orderid = ord.orderid
            WHERE ord.transactionstate = 'completed'
              AND ord.inittime >= %s
              AND ord.inittime < %s;
            """,
            (start, end),
            query_name="staging.accelerate.count",
        )
        accelerate_staging_sum_row = await _fetch_one(
            payment_staging_conn,
            """
            SELECT COALESCE(SUM(links.Amount), 0)
            FROM CollectionPayerInfo links
            JOIN CardTransactions ord ON links.orderid = ord.orderid
            WHERE ord.transactionstate = 'completed'
              AND ord.inittime >= %s
              AND ord.inittime < %s;
            """,
            (start, end),
            query_name="staging.accelerate.sum",
        )

        accelerate_main_count = _to_int(accelerate_main_count_row[0])
        accelerate_prod_count = _to_int(accelerate_prod_count_row[0])
        accelerate_staging_count = _to_int(accelerate_staging_count_row[0])

        accelerate_main_amount = _to_decimal(accelerate_main_sum_row[0])
        accelerate_prod_amount = _to_decimal(accelerate_prod_sum_row[0])
        accelerate_staging_amount = _to_decimal(accelerate_staging_sum_row[0])

        accelerate_total_count = (
            accelerate_main_count + accelerate_prod_count + accelerate_staging_count
        )
        accelerate_total_amount = (
            accelerate_main_amount + accelerate_prod_amount + accelerate_staging_amount
        )

        # Madobi metrics: payment(prod) + payment(staging) + legacy(main)
        _progress("[STEP] Madobi metrics")
        excluded_accounts = await _fetch_migrated_wallet_accounts("WALLET_DB_")
        _progress(f"[STEP] Wallet exclusion accounts loaded: {len(excluded_accounts)}")
        madobi_prod_count, madobi_prod_amount = await _fetch_payment_attempt_metrics(
            payment_prod_conn,
            "PaymentAttempts",
            start,
            end,
            excluded_accounts,
        )
        madobi_staging_count, madobi_staging_amount = await _fetch_payment_attempt_metrics(
            payment_staging_conn,
            "PaymentAttempts",
            start,
            end,
            excluded_accounts,
        )

        madobi_legacy_sum_row = await _fetch_one(
            main_conn,
            """
            SELECT COALESCE(SUM(wallet.amount), 0)
            FROM madobi_notificationitems madobi
            JOIN membersitems members ON madobi.receiver = members.account_number
            JOIN wallet_transactionitems wallet
              ON madobi.transaction_id = wallet.title
             AND members.itemid = wallet.user
            WHERE wallet.time_stamp >= %s
              AND wallet.time_stamp < %s;
            """,
            (start, end),
            query_name="main.madobi.legacy.sum",
        )
        madobi_legacy_count_row = await _fetch_one(
            main_conn,
            """
            SELECT COUNT(wallet.itemid)
            FROM madobi_notificationitems madobi
            JOIN membersitems members ON madobi.receiver = members.account_number
            JOIN wallet_transactionitems wallet
              ON madobi.transaction_id = wallet.title
             AND members.itemid = wallet.user
            WHERE wallet.time_stamp >= %s
              AND wallet.time_stamp < %s;
            """,
            (start, end),
            query_name="main.madobi.legacy.count",
        )

        madobi_legacy_amount = _to_decimal(madobi_legacy_sum_row[0])
        madobi_legacy_count = _to_int(madobi_legacy_count_row[0])

        madobi_total_amount = madobi_prod_amount + madobi_staging_amount + madobi_legacy_amount
        madobi_total_count = madobi_prod_count + madobi_staging_count + madobi_legacy_count

        summary = {
            "timezone": "Africa/Lagos",
            "report_month": report_month,
            "window_start": start,
            "window_end_exclusive": end,
            "generated_at": generated_at,
            "metrics": {
                "adept_transactions_amount_ngn": _decimal_to_string(adept_amount),
                "adept_transactions_count": adept_count,
                "wallet_monnify_topups_amount_ngn": _decimal_to_string(monnify_amount),
                "wallet_monnify_topups_count": monnify_count,
                "accelerate_payments_amount_ngn": _decimal_to_string(accelerate_total_amount),
                "accelerate_payments_count": accelerate_total_count,
                "madobi_topups_amount_ngn": _decimal_to_string(madobi_total_amount),
                "madobi_topups_count": madobi_total_count,
            },
            "breakdown": {
                "accelerate": {
                    "main_count": accelerate_main_count,
                    "prod_count": accelerate_prod_count,
                    "staging_count": accelerate_staging_count,
                    "main_amount_ngn": _decimal_to_string(accelerate_main_amount),
                    "prod_amount_ngn": _decimal_to_string(accelerate_prod_amount),
                    "staging_amount_ngn": _decimal_to_string(accelerate_staging_amount),
                },
                "madobi": {
                    "wallet_exclusion_count": len(excluded_accounts),
                    "prod_count": madobi_prod_count,
                    "staging_count": madobi_staging_count,
                    "legacy_count": madobi_legacy_count,
                    "prod_amount_ngn": _decimal_to_string(madobi_prod_amount),
                    "staging_amount_ngn": _decimal_to_string(madobi_staging_amount),
                    "legacy_amount_ngn": _decimal_to_string(madobi_legacy_amount),
                },
            },
        }
        _progress(f"[ACTIVITY] Monthly funding summary computed for {report_month}")
        return summary
    finally:
        _progress("[DB] Closing MySQL connections")
        main_conn.close()
        payment_prod_conn.close()
        payment_staging_conn.close()


def _get_email_recipients() -> tuple[list[str], list[str]]:
    to_raw = _require_env("MONTHLY_SUMMARY_EMAIL_TO")
    cc_raw = os.getenv("MONTHLY_SUMMARY_EMAIL_CC", "")
    to_recipients = [item.strip() for item in to_raw.split(",") if item.strip()]
    cc_recipients = [item.strip() for item in cc_raw.split(",") if item.strip()]
    if not to_recipients:
        raise RuntimeError("MONTHLY_SUMMARY_EMAIL_TO has no valid recipients")
    return to_recipients, cc_recipients


def _build_email(summary: dict) -> EmailMessage:
    report_month = summary["report_month"]
    try:
        report_month_display = datetime.strptime(report_month, "%Y-%m").strftime("%b %Y")
    except ValueError:
        report_month_display = report_month
    metrics = summary["metrics"]
    breakdown = summary["breakdown"]
    window_start = summary["window_start"]
    window_end = summary["window_end_exclusive"]
    generated_at = summary["generated_at"]

    subject_prefix = os.getenv("MONTHLY_SUMMARY_EMAIL_SUBJECT_PREFIX", "Monthly Summary")
    subject = f"{subject_prefix} - {report_month_display}"

    smtp_user = _require_env("MONTHLY_SUMMARY_ZOHO_SMTP_USERNAME")
    sender = os.getenv("MONTHLY_SUMMARY_EMAIL_FROM", smtp_user)
    to_recipients, cc_recipients = _get_email_recipients()

    body_lines = [
        "Below is the summary of the month",
        "",
        f"Report Month: {report_month_display}",
        f"Timezone: Africa/Lagos",
        f"Window: {window_start} to {window_end} (end exclusive)",
        f"Generated At: {generated_at}",
        "",
        "Metrics",
        f"- Adept Transactions Amount (NGN): {_format_amount(metrics['adept_transactions_amount_ngn'])}",
        f"- Adept Transactions Count: {metrics['adept_transactions_count']:,}\n",
        f"- Wallet Topups via Monnify Amount (NGN): {_format_amount(metrics['wallet_monnify_topups_amount_ngn'])}",
        f"- Wallet Topups via Monnify Count: {metrics['wallet_monnify_topups_count']:,}\n",
        f"- Accelerate Payments Amount (NGN): {_format_amount(metrics['accelerate_payments_amount_ngn'])}",
        f"- Accelerate Payments Count: {metrics['accelerate_payments_count']:,}\n",
        f"- Wallet Topups via Madobi Amount (NGN): {_format_amount(metrics['madobi_topups_amount_ngn'])}",
        f"- Wallet Topups via Madobi Count: {metrics['madobi_topups_count']:,}",
        "",
        "Breakdown for Tech Team- Accelerate",
        f"- Main Count: {breakdown['accelerate']['main_count']:,}",
        f"- Prod Count: {breakdown['accelerate']['prod_count']:,}",
        f"- Staging Count: {breakdown['accelerate']['staging_count']:,}",
        f"- Main Amount (NGN): {_format_amount(breakdown['accelerate']['main_amount_ngn'])}",
        f"- Prod Amount (NGN): {_format_amount(breakdown['accelerate']['prod_amount_ngn'])}",
        f"- Staging Amount (NGN): {_format_amount(breakdown['accelerate']['staging_amount_ngn'])}",
        "",
        "Breakdown for Tech Team - Madobi",
        f"- Wallet Exclusion Count: {breakdown['madobi']['wallet_exclusion_count']:,}",
        f"- Prod Count: {breakdown['madobi']['prod_count']:,}",
        f"- Staging Count: {breakdown['madobi']['staging_count']:,}",
        f"- Legacy Count: {breakdown['madobi']['legacy_count']:,}",
        f"- Prod Amount (NGN): {_format_amount(breakdown['madobi']['prod_amount_ngn'])}",
        f"- Staging Amount (NGN): {_format_amount(breakdown['madobi']['staging_amount_ngn'])}",
        f"- Legacy Amount (NGN): {_format_amount(breakdown['madobi']['legacy_amount_ngn'])}",
    ]
    body = "\n".join(body_lines)

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = ", ".join(to_recipients)
    if cc_recipients:
        message["Cc"] = ", ".join(cc_recipients)
    message.set_content(body)
    return message


@activity.defn
async def send_monthly_funding_summary_email(summary: dict) -> dict:
    _progress(f"[ACTIVITY] send_monthly_funding_summary_email started report_month={summary.get('report_month')}")
    smtp_host = os.getenv("MONTHLY_SUMMARY_ZOHO_SMTP_HOST", "smtp.zoho.com")
    smtp_port = int(os.getenv("MONTHLY_SUMMARY_ZOHO_SMTP_PORT", "465"))
    smtp_user = _require_env("MONTHLY_SUMMARY_ZOHO_SMTP_USERNAME")
    smtp_password = _require_env("MONTHLY_SUMMARY_ZOHO_SMTP_PASSWORD")

    message = _build_email(summary)
    recipients = []
    for header in ("To", "Cc"):
        if message.get(header):
            recipients.extend([item.strip() for item in message.get(header, "").split(",") if item.strip()])

    with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=30) as smtp:
        _progress(f"[EMAIL] Connecting to SMTP host={smtp_host} port={smtp_port}")
        smtp.login(smtp_user, smtp_password)
        _progress("[EMAIL] SMTP login successful")
        smtp.send_message(message, to_addrs=recipients)
        _progress(f"[EMAIL] Message sent to {', '.join(recipients)}")

    _progress(
        f"[ACTIVITY] Monthly funding summary email sent for {summary.get('report_month')}"
    )
    return {
        "status": "sent",
        "subject": message["Subject"],
        "recipients": recipients,
    }
