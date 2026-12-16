from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import csv
import re

import pymysql
from pymysql.cursors import DictCursor, SSDictCursor
import psycopg2

from .config import Settings
from .general_metrics import (
    _amount_expression,
    _build_core_week_stats,
    _format_count,
    _format_currency,
    _format_rate,
    _get_week_bounds,
    _percentage_change_text,
    _success_condition,
    _transaction_date_expression,
)


@dataclass(frozen=True)
class TotalNewUsersTrendSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class TransactionsByUserTypeSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


@dataclass(frozen=True)
class WeeklyGrowthSnapshotSlideData:
    subtitle: str
    metrics: dict[str, str]


def _safe_identifier(value: str | None, fallback: str) -> str:
    candidate = (value or fallback).strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", candidate):
        raise ValueError(f"Invalid SQL identifier: {candidate}")
    return candidate


def _calculate_wow_percentage(last_value: int | float, current_value: int | float) -> str:
    """Return WoW percentage as '+X%' or '-X%' so add_metrics() renders the arrow on the next line."""
    if last_value == 0:
        return "+100%" if current_value > 0 else ""
    wow_pct = ((current_value - last_value) / last_value) * 100
    if wow_pct == 0:
        return ""
    return f"{wow_pct:+.0f}%"


def _signup_source_cache_key(settings: Settings) -> tuple[str, ...]:
    return (
        str(settings.user_mgt_host or ""),
        str(settings.user_mgt_port or ""),
        str(settings.user_mgt_dbname or ""),
        str(settings.user_mgt_username or ""),
        str(settings.user_mgt_users_table or "users"),
        str(settings.user_mgt_merchants_table or "merchants"),
        str(settings.postgres_host or ""),
        str(settings.postgres_port or ""),
        str(settings.postgres_database or ""),
        str(settings.postgres_username or ""),
    )


def _empty_signup_source_split_data(subtitle: str) -> "SignupSourceSplitSlideData":
    return SignupSourceSplitSlideData(
        subtitle=subtitle,
        categories=[],
        approved_percentages=[],
        unapproved_percentages=[],
    )


def _normalize_signup_source(raw_source: str) -> str:
    source = (raw_source or "").strip().lower()
    if source in {"", "unknown", "none", "null", "n/a", "na", "nil"}:
        return ""
    if "agent" in source:
        return "Agent"
    if "referral" in source or source in {"ref", "refer"}:
        return "Referral"
    if "web" in source or "browser" in source:
        return "Web"
    if "ussd" in source:
        return "USSD"
    if "api" in source:
        return "API"
    if any(token in source for token in ("mobile", "android", "ios", "iphone", "phone")):
        return "Mobile App"
    return source.replace("_", " ").strip().title()


def _as_naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _fetch_merchant_status_by_ids(
    settings: Settings,
    merchants_table: str,
    business_ids: list[str],
    merchant_created_from=None,
    merchant_created_to=None,
) -> dict[str, str]:
    if not business_ids:
        return {}

    merchant_status_by_id: dict[str, str] = {}
    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    try:
        with connection.cursor() as cursor:
            chunk_size = 1000
            for index in range(0, len(business_ids), chunk_size):
                chunk = business_ids[index:index + chunk_size]
                placeholders = ",".join(["%s"] * len(chunk))
                merchants_query = f"""
                    SELECT CAST(id AS CHAR) AS id, LOWER(COALESCE(kyc_status, '')) AS kyc_status
                    FROM `{merchants_table}`
                    WHERE id IN ({placeholders})
                """
                params: list[object] = list(chunk)
                if merchant_created_from is not None and merchant_created_to is not None:
                    merchants_query += " AND created_at >= %s AND created_at < %s"
                    params.extend([merchant_created_from, merchant_created_to])
                cursor.execute(merchants_query, params)
                for row in cursor.fetchall() or []:
                    merchant_id = str(row.get("id") or "").strip()
                    if merchant_id:
                        merchant_status_by_id[merchant_id] = str(row.get("kyc_status") or "").strip().lower()
    finally:
        connection.close()

    return merchant_status_by_id


def _fetch_all_merchant_statuses(
    settings: Settings,
    merchants_table: str,
) -> dict[str, str]:
    """Fetch all merchant id→kyc_status in one query. Used for the inception slide."""
    merchant_status_by_id: dict[str, str] = {}
    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=60,
        write_timeout=60,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT CAST(id AS CHAR) AS id, LOWER(COALESCE(kyc_status, '')) AS kyc_status"
                f" FROM `{merchants_table}`"
            )
            for row in cursor.fetchall() or []:
                merchant_id = str(row.get("id") or "").strip()
                if merchant_id:
                    merchant_status_by_id[merchant_id] = str(row.get("kyc_status") or "").strip().lower()
    finally:
        connection.close()
    return merchant_status_by_id


def _fetch_merchant_statuses_by_created_range(
    settings: Settings,
    merchants_table: str,
    merchant_created_from,
    merchant_created_to,
) -> dict[str, str]:
    merchant_status_by_id: dict[str, str] = {}
    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=60,
        write_timeout=60,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT CAST(id AS CHAR) AS id, LOWER(COALESCE(kyc_status, '')) AS kyc_status
                FROM `{merchants_table}`
                WHERE created_at >= %s AND created_at < %s
                """,
                (merchant_created_from, merchant_created_to),
            )
            for row in cursor.fetchall() or []:
                merchant_id = str(row.get("id") or "").strip()
                if merchant_id:
                    merchant_status_by_id[merchant_id] = str(row.get("kyc_status") or "").strip().lower()
    finally:
        connection.close()
    return merchant_status_by_id


def _get_signup_source_base_data(settings: Settings) -> "_SignupSourceBaseData":
    cache_key = _signup_source_cache_key(settings)
    cached = _SIGNUP_SOURCE_BASE_CACHE.get(cache_key)
    if cached is not None:
        return cached

    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
            settings.postgres_host,
            settings.postgres_port,
            settings.postgres_database,
            settings.postgres_username,
            settings.postgres_password,
        ]
    ):
        raise ValueError("Missing user_mgt or postgres settings in environment.")

    users_table = _safe_identifier(settings.user_mgt_users_table, "users")
    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")
    users_query = f"""
        SELECT
            CAST(id AS CHAR) AS user_id,
            legacy_user_id,
            LOWER(TRIM(device_type)) AS signup_source,
            created_at
        FROM `{users_table}`
        WHERE is_migrated_user = 1
          AND migrated_user_category IN ('main-user', 'main_user')
          AND device_type IS NOT NULL
          AND TRIM(device_type) <> ''
          AND LOWER(TRIM(device_type)) NOT IN ('unknown', 'null', 'none', 'n/a', 'na', 'nil')
    """

    mysql_connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    try:
        with mysql_connection.cursor() as cursor:
            cursor.execute(users_query)
            raw_user_rows = cursor.fetchall() or []
    finally:
        mysql_connection.close()

    user_rows: list[_SignupSourceUserRecord] = []
    for row in raw_user_rows:
        user_id = str(row.get("user_id") or "").strip()
        if not user_id:
            continue
        legacy_user_id = row.get("legacy_user_id")
        try:
            normalized_legacy_user_id = int(legacy_user_id) if legacy_user_id not in (None, "") else None
        except (TypeError, ValueError):
            normalized_legacy_user_id = None
        user_rows.append(
            _SignupSourceUserRecord(
                user_id=user_id,
                legacy_user_id=normalized_legacy_user_id,
                signup_source=str(row.get("signup_source") or "unknown"),
                created_at=row.get("created_at"),
            )
        )

    if not user_rows:
        base_data = _SignupSourceBaseData([], {}, {}, {})
        _SIGNUP_SOURCE_BASE_CACHE[cache_key] = base_data
        return base_data

    user_ids_set = {row.user_id for row in user_rows if row.user_id}
    legacy_ids_set = {row.legacy_user_id for row in user_rows if row.legacy_user_id is not None}

    pg_connection = psycopg2.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_database,
        user=settings.postgres_username,
        password=settings.postgres_password,
        connect_timeout=20,
    )
    wallet_rows: list[tuple[object, object, object]] = []
    try:
        with pg_connection.cursor() as cursor:
            # Single broad query — no user_id filter to avoid hundreds of chunked round trips.
            # We filter in Python after fetching.
            cursor.execute(
                """
                SELECT
                    CAST(user_id AS TEXT) AS user_id,
                    legacy_id,
                    CAST(business_id AS TEXT) AS business_id
                FROM wallet
                WHERE business_id IS NOT NULL
                  AND LOWER(COALESCE(type, '')) = 'main-user'
                  AND LOWER(COALESCE(category, '')) = 'main'
                """
            )
            for pg_row in cursor:
                pg_user_id = str(pg_row[0] or "").strip() if pg_row[0] is not None else ""
                pg_legacy_id = pg_row[1]
                pg_business_id = pg_row[2]
                if pg_user_id in user_ids_set:
                    wallet_rows.append(pg_row)
                    continue
                if pg_legacy_id is not None:
                    try:
                        if int(pg_legacy_id) in legacy_ids_set:
                            wallet_rows.append(pg_row)
                    except (TypeError, ValueError):
                        pass
    finally:
        pg_connection.close()

    business_by_user_id: dict[str, str] = {}
    business_by_legacy_id: dict[int, str] = {}
    business_ids: set[str] = set()

    for user_id, legacy_id, business_id in wallet_rows:
        business_id_text = str(business_id or "").strip()
        if not business_id_text:
            continue
        if user_id is not None:
            user_key = str(user_id).strip()
            if user_key and user_key not in business_by_user_id:
                business_by_user_id[user_key] = business_id_text
        if legacy_id is not None:
            try:
                legacy_key = int(legacy_id)
                if legacy_key not in business_by_legacy_id:
                    business_by_legacy_id[legacy_key] = business_id_text
            except (TypeError, ValueError):
                pass
        business_ids.add(business_id_text)

    # Single broad merchants query — avoids hundreds of chunked round trips for inception slide.
    merchant_status_by_id = _fetch_all_merchant_statuses(settings, merchants_table)
    base_data = _SignupSourceBaseData(
        user_rows=user_rows,
        business_by_user_id=business_by_user_id,
        business_by_legacy_id=business_by_legacy_id,
        merchant_status_by_id=merchant_status_by_id,
    )
    _SIGNUP_SOURCE_BASE_CACHE[cache_key] = base_data
    return base_data


def build_total_new_users_trend(collection, settings: Settings) -> TotalNewUsersTrendSlideData:
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    users_table = _safe_identifier(settings.user_mgt_users_table, "users")
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    query = f"""
        SELECT
            DAYOFWEEK(created_at) AS day_of_week,
            CASE
                WHEN created_at >= %s THEN 'this_week'
                ELSE 'last_week'
            END AS period,
            COUNT(*) AS total
        FROM `{users_table}`
        WHERE is_migrated_user = 0
          AND created_at >= %s
          AND created_at < %s
        GROUP BY DAYOFWEEK(created_at), period
        ORDER BY DAYOFWEEK(created_at)
    """

    last_week_counts = {i: 0 for i in range(1, 8)}
    this_week_counts = {i: 0 for i in range(1, 8)}

    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (current_week_start, previous_week_start, current_week_end),
            )
            rows = cursor.fetchall()
    finally:
        connection.close()

    for row in rows:
        day_of_week = int(row.get("day_of_week", 0))
        period = str(row.get("period", "last_week"))
        total = int(row.get("total", 0))
        if 1 <= day_of_week <= 7:
            if period == "this_week":
                this_week_counts[day_of_week] = total
            else:
                last_week_counts[day_of_week] = total

    day_names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    categories = [day_names[i - 1] for i in range(1, 8)]
    last_week_values = [last_week_counts[i] for i in range(1, 8)]
    this_week_values = [this_week_counts[i] for i in range(1, 8)]

    subtitle = (
        "Total new users by day | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return TotalNewUsersTrendSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_transactions_by_user_type(
    collection,
    settings: Settings,
) -> TransactionsByUserTypeSlideData:
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    approved_query = f"""
        SELECT merchant_code
        FROM `{merchants_table}`
        WHERE kyc_status = 'approved'
          AND merchant_code IS NOT NULL
          AND merchant_code != ''
    """
    registered_query = f"""
        SELECT merchant_code
        FROM `{merchants_table}`
        WHERE kyc_status = 'approved'
          AND business_type = 'registered'
          AND merchant_code IS NOT NULL
          AND merchant_code != ''
    """

    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(approved_query)
            approved_rows = cursor.fetchall()
            cursor.execute(registered_query)
            registered_rows = cursor.fetchall()
    finally:
        connection.close()

    new_user_codes = {
        str(row.get("merchant_code", "")).strip().upper()
        for row in approved_rows
        if str(row.get("merchant_code", "")).strip()
    }
    registered_user_codes = {
        str(row.get("merchant_code", "")).strip().upper()
        for row in registered_rows
        if str(row.get("merchant_code", "")).strip()
    }

    if not new_user_codes and not registered_user_codes:
        subtitle = (
            "Transactions by user type | "
            f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
            "vs previous week"
        )
        return TransactionsByUserTypeSlideData(
            subtitle=subtitle,
            categories=["New Users", "Registered Users"],
            last_week_values=[0.0, 0.0],
            this_week_values=[0.0, 0.0],
        )

    def _aggregate_amounts(merchant_codes: set[str]) -> tuple[float, float]:
        if not merchant_codes:
            return 0.0, 0.0

        pipeline = [
            {"$addFields": {"txn_at": _transaction_date_expression()}},
            {
                "$match": {
                    "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
                }
            },
            {
                "$project": {
                    "txn_at": 1,
                    "merchant_code": {
                        "$toUpper": {
                            "$trim": {
                                "input": {"$ifNull": ["$merchant_code", ""]}
                            }
                        }
                    },
                    "amount_value": _amount_expression(),
                    "is_current_week": {
                        "$cond": [
                            {"$gte": ["$txn_at", current_week_start]},
                            True,
                            False,
                        ]
                    },
                }
            },
            {"$match": {"merchant_code": {"$in": list(merchant_codes)}}},
            {
                "$group": {
                    "_id": "$is_current_week",
                    "total_amount": {"$sum": "$amount_value"},
                }
            },
        ]

        current_total = 0.0
        previous_total = 0.0
        for row in collection.aggregate(pipeline):
            is_current_week = bool(row.get("_id", False))
            total_amount = float(row.get("total_amount", 0.0))
            if is_current_week:
                current_total = total_amount
            else:
                previous_total = total_amount
        return previous_total, current_total

    new_prev, new_curr = _aggregate_amounts(new_user_codes)
    reg_prev, reg_curr = _aggregate_amounts(registered_user_codes)

    subtitle = (
        "Transactions by user type | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return TransactionsByUserTypeSlideData(
        subtitle=subtitle,
        categories=["New Users", "Registered Users"],
        last_week_values=[round(new_prev, 2), round(reg_prev, 2)],
        this_week_values=[round(new_curr, 2), round(reg_curr, 2)],
    )


def build_weekly_growth_snapshot(
    collection,
    settings: Settings,
) -> WeeklyGrowthSnapshotSlideData:
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    users_table = _safe_identifier(settings.user_mgt_users_table, "users")
    stats = _build_core_week_stats(collection)
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    new_users_query = f"""
        SELECT
            CASE
                WHEN created_at >= %s THEN 'this_week'
                ELSE 'last_week'
            END AS period,
            id,
            COUNT(*) AS total
        FROM `{users_table}`
        WHERE is_migrated_user = 0
          AND created_at >= %s
          AND created_at < %s
        GROUP BY period, id
    """

    new_users_counts = {"last_week": 0, "this_week": 0}
    new_user_ids_by_period: dict[str, set[str]] = {"last_week": set(), "this_week": set()}

    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                new_users_query,
                (current_week_start, previous_week_start, current_week_end),
            )
            for row in cursor.fetchall():
                period = str(row.get("period", "last_week"))
                user_id = str(row.get("id", "")).strip()
                if user_id:
                    new_user_ids_by_period[period].add(user_id)
    finally:
        connection.close()

    new_users_counts["last_week"] = len(new_user_ids_by_period["last_week"])
    new_users_counts["this_week"] = len(new_user_ids_by_period["this_week"])

    def _activated_new_users(user_ids: set[str], period_start, period_end) -> int:
        if not user_ids:
            return 0

        pipeline = [
            {"$addFields": {"txn_at": _transaction_date_expression()}},
            {
                "$match": {
                    "txn_at": {"$gte": period_start, "$lt": period_end},
                }
            },
            {
                "$project": {
                    "user_id": {
                        "$toString": {
                            "$ifNull": ["$user_id", ""]
                        }
                    },
                    "is_success": {"$cond": [_success_condition(), 1, 0]},
                }
            },
            {
                "$match": {
                    "user_id": {"$in": list(user_ids)},
                    "is_success": 1,
                }
            },
            {"$group": {"_id": "$user_id"}},
            {"$count": "activated_users"},
        ]

        rows = list(collection.aggregate(pipeline))
        if not rows:
            return 0
        return int(rows[0].get("activated_users", 0))

    previous_total_users = float(len(stats.previous_users))
    current_total_users = float(len(stats.current_users))
    previous_new_users = float(new_users_counts["last_week"])
    current_new_users = float(new_users_counts["this_week"])
    previous_activated_new_users = float(
        _activated_new_users(
            new_user_ids_by_period["last_week"],
            previous_week_start,
            current_week_start,
        )
    )
    current_activated_new_users = float(
        _activated_new_users(
            new_user_ids_by_period["this_week"],
            current_week_start,
            current_week_end,
        )
    )
    previous_activation_rate = (
        previous_activated_new_users / previous_new_users * 100
        if previous_new_users
        else 0.0
    )
    current_activation_rate = (
        current_activated_new_users / current_new_users * 100
        if current_new_users
        else 0.0
    )

    metrics = {
        "Total Users": (
            f"{_format_count(current_total_users)} "
            f"{_percentage_change_text(current_total_users, previous_total_users)}"
        ),
        "Total New Users": (
            f"{_format_count(current_new_users)} "
            f"{_percentage_change_text(current_new_users, previous_new_users)}"
        ),
        "Activation Rates": (
            f"{_format_rate(current_activation_rate)} "
            f"{_percentage_change_text(current_activation_rate, previous_activation_rate)}"
        ),
        "Total Transactions": (
            f"{_format_count(stats.current_transactions)} "
            f"{_percentage_change_text(stats.current_transactions, stats.previous_transactions)}"
        ),
        "Total Revenue": (
            f"{_format_currency(stats.current_tpv)} "
            f"{_percentage_change_text(stats.current_tpv, stats.previous_tpv)}"
        ),
    }

    subtitle = (
        "Weekly growth snapshot | "
        f"{stats.current_week_start:%d %b %Y} to {(stats.current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return WeeklyGrowthSnapshotSlideData(
        subtitle=subtitle,
        metrics=metrics,
    )


@dataclass(frozen=True)
class MerchantAnalyticsSlideData:
    total_approved: int
    total_unapproved: int
    total_approved_previous: int
    total_unapproved_previous: int
    new_approved_this_week: int
    new_unapproved_this_week: int
    new_approved_last_week: int
    new_unapproved_last_week: int


@dataclass(frozen=True)
class MerchantKycSummaryTableSlideData:
    subtitle: str
    headers: list[str]
    rows: list[list[str]]


@dataclass(frozen=True)
class UserAnalyticsSlideData:
    total_signup_users_inception: int
    total_new_signup_users_this_week: int


@dataclass(frozen=True)
class UserActivityStatusSlideData:
    subtitle: str
    metrics: dict[str, str]


@dataclass(frozen=True)
class SubUserServiceVolumeSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


@dataclass(frozen=True)
class AdeptAnalyticsSlideData:
    subtitle: str
    metrics: dict[str, str]


@dataclass(frozen=True)
class AdeptSourceDistributionSlideData:
    subtitle: str
    categories: list[str]
    values: list[int]


@dataclass(frozen=True)
class AdeptOperationalKpiSlideData:
    subtitle: str
    metrics: dict[str, str]


@dataclass(frozen=True)
class AdeptSuccessRateBreakdownSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


@dataclass(frozen=True)
class ServiceVolumeByServiceSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


@dataclass(frozen=True)
class ServiceCountByServiceSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class CashierRemittanceKpiSlideData:
    subtitle: str
    metrics: dict[str, str]


@dataclass(frozen=True)
class CashierPerformanceRankingSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


@dataclass(frozen=True)
class ApprovedBreakdownSlideData:
    total_startup_approved: int
    total_registered_approved: int
    total_unfunded_merchants: int
    total_startup_approved_previous: int
    total_registered_approved_previous: int
    total_unfunded_merchants_previous: int


@dataclass(frozen=True)
class FundedMerchantStatusSlideData:
    total_funded_merchants: int
    funded_active_merchants: int
    funded_inactive_merchants: int


@dataclass(frozen=True)
class UnapprovedBreakdownSlideData:
    total_unapproved_merchants: int
    total_unapproved_startup: int
    total_unapproved_registered: int
    kyc_not_started: int
    kyc_in_progress: int
    total_unapproved_merchants_previous: int
    total_unapproved_startup_previous: int
    total_unapproved_registered_previous: int


@dataclass(frozen=True)
class SignupSourceSplitSlideData:
    subtitle: str
    categories: list[str]
    approved_percentages: list[float]
    unapproved_percentages: list[float]


@dataclass(frozen=True)
class _SignupSourceUserRecord:
    user_id: str
    legacy_user_id: int | None
    signup_source: str
    created_at: object


@dataclass(frozen=True)
class _SignupSourceBaseData:
    user_rows: list[_SignupSourceUserRecord]
    business_by_user_id: dict[str, str]
    business_by_legacy_id: dict[int, str]
    merchant_status_by_id: dict[str, str]


_SIGNUP_SOURCE_BASE_CACHE: dict[tuple[str, ...], _SignupSourceBaseData] = {}


def build_merchant_analytics(
    collection,
    settings: Settings,
) -> MerchantAnalyticsSlideData:
    """
    Queries the merchants table in user_mgt for four KPI values:
      - Total merchants approved from inception
      - Total merchants unapproved (pending / any non-approved) from inception
      - New merchants approved this week (created_at within current week)
      - New merchants unapproved this week
    """
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    query = f"""
        SELECT
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) = 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_approved,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) = 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_approved_previous,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_unapproved,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_unapproved_previous,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) = 'approved'
                     AND created_at >= %s
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS new_approved_this_week,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) = 'approved'
                     AND created_at >= %s
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS new_approved_last_week,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND created_at >= %s
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS new_unapproved_this_week,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND created_at >= %s
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS new_unapproved_last_week
        FROM `{merchants_table}`
    """

    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (
                    current_week_end,
                    current_week_start,
                    current_week_end,
                    current_week_start,
                    current_week_start,
                    current_week_end,
                    previous_week_start,
                    current_week_start,
                    current_week_start,
                    current_week_end,
                    previous_week_start,
                    current_week_start,
                ),
            )
            row = cursor.fetchone() or {}
    finally:
        connection.close()

    return MerchantAnalyticsSlideData(
        total_approved=int(row.get("total_approved") or 0),
        total_unapproved=int(row.get("total_unapproved") or 0),
        total_approved_previous=int(row.get("total_approved_previous") or 0),
        total_unapproved_previous=int(row.get("total_unapproved_previous") or 0),
        new_approved_this_week=int(row.get("new_approved_this_week") or 0),
        new_unapproved_this_week=int(row.get("new_unapproved_this_week") or 0),
        new_approved_last_week=int(row.get("new_approved_last_week") or 0),
        new_unapproved_last_week=int(row.get("new_unapproved_last_week") or 0),
    )


def build_merchant_kyc_summary_table(
    collection,
    settings: Settings,
) -> MerchantKycSummaryTableSlideData:
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    this_month_start = current_week_start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if this_month_start.month == 12:
        next_month_start = this_month_start.replace(year=this_month_start.year + 1, month=1)
    else:
        next_month_start = this_month_start.replace(month=this_month_start.month + 1)
    if this_month_start.month == 1:
        last_month_start = this_month_start.replace(year=this_month_start.year - 1, month=12)
    else:
        last_month_start = this_month_start.replace(month=this_month_start.month - 1)

    period_windows: list[tuple[str, datetime | None, datetime | None]] = [
        ("this_week", current_week_start, current_week_end),
        ("last_week", previous_week_start, current_week_start),
        ("this_month", this_month_start, next_month_start),
        ("last_month", last_month_start, this_month_start),
        ("from_inception", None, None),
    ]

    def _fetch_period_stats(cursor, start_at, end_at) -> dict[str, int | float]:
        base_query = f"""
            SELECT
                COUNT(*) AS total_kyc,
                SUM(CASE WHEN LOWER(COALESCE(kyc_status, '')) = 'approved' THEN 1 ELSE 0 END) AS total_approvals,
                SUM(
                    CASE
                        WHEN LOWER(COALESCE(kyc_status, '')) = 'approved'
                         AND LOWER(COALESCE(business_type, '')) = 'startup'
                        THEN 1 ELSE 0
                    END
                ) AS total_startup_approval,
                SUM(
                    CASE
                        WHEN LOWER(COALESCE(kyc_status, '')) = 'approved'
                         AND LOWER(COALESCE(business_type, '')) IN ('registered', 'registered business')
                        THEN 1 ELSE 0
                    END
                ) AS registered_business_approvals,
                SUM(
                    CASE
                        WHEN LOWER(COALESCE(kyc_status, '')) IN ('rejected', 'declined')
                        THEN 1 ELSE 0
                    END
                ) AS total_rejections
            FROM `{merchants_table}`
        """

        params: tuple[object, ...] = ()
        if start_at is not None and end_at is not None:
            base_query += " WHERE created_at >= %s AND created_at < %s"
            params = (start_at, end_at)

        cursor.execute(base_query, params)
        row = cursor.fetchone() or {}

        total_kyc = int(row.get("total_kyc") or 0)
        total_approvals = int(row.get("total_approvals") or 0)
        total_startup_approval = int(row.get("total_startup_approval") or 0)
        registered_business_approvals = int(row.get("registered_business_approvals") or 0)
        total_rejections = int(row.get("total_rejections") or 0)

        approval_rate = (total_approvals / total_kyc * 100) if total_kyc else 0.0
        rejection_rate = (total_rejections / total_kyc * 100) if total_kyc else 0.0

        return {
            "total_kyc": total_kyc,
            "total_approvals": total_approvals,
            "total_startup_approval": total_startup_approval,
            "registered_business_approvals": registered_business_approvals,
            "total_rejections": total_rejections,
            "approval_rate": approval_rate,
            "rejection_rate": rejection_rate,
        }

    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=30,
        write_timeout=30,
    )

    period_stats: dict[str, dict[str, int | float]] = {}
    try:
        with connection.cursor() as cursor:
            for period_key, start_at, end_at in period_windows:
                period_stats[period_key] = _fetch_period_stats(cursor, start_at, end_at)
    finally:
        connection.close()

    period_columns = ["this_week", "last_week", "this_month", "last_month", "from_inception"]

    def _count_values(metric_key: str) -> list[str]:
        return [
            _format_count(int(period_stats[column].get(metric_key) or 0))
            for column in period_columns
        ]

    def _rate_values(metric_key: str) -> list[str]:
        return [
            _format_rate(float(period_stats[column].get(metric_key) or 0.0))
            for column in period_columns
        ]

    rows: list[list[str]] = [
        ["Total KYC", *_count_values("total_kyc")],
        ["Total Approvals", *_count_values("total_approvals")],
        ["Total Startup Approval", *_count_values("total_startup_approval")],
        ["Registered Business Approvals", *_count_values("registered_business_approvals")],
        ["Total Rejections", *_count_values("total_rejections")],
        ["Approval Rate", *_rate_values("approval_rate")],
        ["Rejection Rate", *_rate_values("rejection_rate")],
    ]

    subtitle = (
        "Merchant KYC and approval/rejection performance by period "
        "(this week, last week, this month, last month, inception)"
    )

    return MerchantKycSummaryTableSlideData(
        subtitle=subtitle,
        headers=["Metrics", "This Week", "Last Week", "This Month", "Last Month", "From Inception"],
        rows=rows,
    )


def build_user_analytics(
    collection,
    settings: Settings,
) -> UserAnalyticsSlideData:
    """
    Builds user analytics KPIs from merchant_users for sub-users:
      - Total sign up users from inception
      - Total new sign up users this week
    """
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    merchant_users_table = _safe_identifier("merchant_users", "merchant_users")
    _, current_week_start, current_week_end = _get_week_bounds(collection)

    # Normalize category spelling variants: sub-user, sub_user, and sub user.
    query = f"""
        SELECT
            SUM(
                CASE
                    WHEN REPLACE(REPLACE(LOWER(COALESCE(user_category, '')), '_', '-'), ' ', '-') = 'sub-user'
                    THEN 1 ELSE 0
                END
            ) AS total_signup_users_inception,
            SUM(
                CASE
                    WHEN REPLACE(REPLACE(LOWER(COALESCE(user_category, '')), '_', '-'), ' ', '-') = 'sub-user'
                     AND created_at >= %s
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_new_signup_users_this_week
        FROM `{merchant_users_table}`
    """

    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (current_week_start, current_week_end))
            row = cursor.fetchone() or {}
    finally:
        connection.close()

    return UserAnalyticsSlideData(
        total_signup_users_inception=int(row.get("total_signup_users_inception") or 0),
        total_new_signup_users_this_week=int(row.get("total_new_signup_users_this_week") or 0),
    )


def build_sub_user_activity_status(
    collection,
    settings: Settings,
    lookback_days: int = 30,
) -> UserActivityStatusSlideData:
    """
    Builds sub-user activity KPIs for the last N days.

    Active user: sub-user linked to at least one merchant that transacted
    within the lookback window.
    Inactive user: sub-user linked only to merchants without transactions
    in the same window.
    """
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    _, _, current_week_end = _get_week_bounds(collection)
    window_start = current_week_end - timedelta(days=lookback_days)

    # Pull distinct merchant identifiers with transactions in the rolling window.
    active_merchant_ids: set[str] = set()
    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": window_start, "$lt": current_week_end},
            }
        },
        {
            "$project": {
                "merchant_id": {
                    "$toLower": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": ["$merchant_id", ""]
                                }
                            }
                        }
                    }
                }
            }
        },
        {"$match": {"merchant_id": {"$ne": ""}}},
        {"$group": {"_id": "$merchant_id"}},
    ]
    for row in collection.aggregate(pipeline, allowDiskUse=True):
        merchant_id = str(row.get("_id") or "").strip().lower()
        if merchant_id:
            active_merchant_ids.add(merchant_id)

    merchant_users_table = _safe_identifier("merchant_users", "merchant_users")
    query = f"""
        SELECT
            CAST(mu.user_id AS CHAR) AS user_id,
            CAST(mu.merchant_id AS CHAR) AS merchant_id
        FROM `{merchant_users_table}` mu
        WHERE REPLACE(REPLACE(LOWER(COALESCE(mu.user_category, '')), '_', '-'), ' ', '-') = 'sub-user'
          AND mu.user_id IS NOT NULL
          AND mu.merchant_id IS NOT NULL
        GROUP BY mu.user_id, mu.merchant_id
    """

    user_has_activity: dict[str, bool] = {}
    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=SSDictCursor,
        connect_timeout=20,
        read_timeout=120,
        write_timeout=60,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(query)
            for row in cursor:
                user_id = str(row.get("user_id") or "").strip()
                merchant_id = str(row.get("merchant_id") or "").strip().lower()
                if not user_id or not merchant_id:
                    continue
                if user_id not in user_has_activity:
                    user_has_activity[user_id] = False
                if not user_has_activity[user_id] and merchant_id in active_merchant_ids:
                    user_has_activity[user_id] = True
    finally:
        connection.close()

    total_active_users = sum(1 for is_active in user_has_activity.values() if is_active)
    total_inactive_users = len(user_has_activity) - total_active_users
    subtitle = (
        f"User activity status | last {lookback_days} days "
        f"({window_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y})"
    )
    metrics = {
        "Total Active Users (30 Days)": f"{total_active_users:,}",
        "Total Inactive Users (30 Days)": f"{total_inactive_users:,}",
    }
    return UserActivityStatusSlideData(
        subtitle=subtitle,
        metrics=metrics,
    )


def _fetch_sub_user_merchant_ids(settings: Settings) -> set[str]:
    merchant_users_table = _safe_identifier("merchant_users", "merchant_users")
    merchant_ids: set[str] = set()
    mysql_query = f"""
        SELECT DISTINCT CAST(mu.merchant_id AS CHAR) AS merchant_id
        FROM `{merchant_users_table}` mu
        WHERE REPLACE(REPLACE(LOWER(COALESCE(mu.user_category, '')), '_', '-'), ' ', '-') = 'sub-user'
          AND mu.merchant_id IS NOT NULL
    """

    mysql_connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=SSDictCursor,
        connect_timeout=20,
        read_timeout=120,
        write_timeout=60,
    )
    try:
        with mysql_connection.cursor() as cursor:
            cursor.execute(mysql_query)
            for row in cursor:
                merchant_id = str(row.get("merchant_id") or "").strip().lower()
                if merchant_id:
                    merchant_ids.add(merchant_id)
    finally:
        mysql_connection.close()

    return merchant_ids


def _normalize_join_key(value) -> str:
    text = str(value or "").strip().lower()
    uuid_match = re.search(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        text,
    )
    if uuid_match:
        return uuid_match.group(0)
    return text


def _normalized_user_key_expression(field_name: str):
    """Normalize Mongo user-like identifiers and extract embedded UUID when present."""
    raw_text = {
        "$toLower": {
            "$trim": {
                "input": {
                    "$toString": {
                        "$ifNull": [f"${field_name}", ""]
                    }
                }
            }
        }
    }
    return {
        "$let": {
            "vars": {
                "raw": raw_text,
                "found": {
                    "$regexFind": {
                        "input": raw_text,
                        "regex": "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                    }
                },
            },
            "in": {
                "$ifNull": ["$$found.match", "$$raw"]
            },
        }
    }


def _coerce_datetime(value) -> datetime | None:
    if isinstance(value, datetime):
        return _as_naive_utc(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        normalized = text.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
            return _as_naive_utc(parsed)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    return datetime.strptime(text, fmt)
                except ValueError:
                    continue
    return None


def _normalize_adept_source(generated_by, item_type, request_url) -> str:
    parts = [
        str(generated_by or "").strip().lower(),
        str(item_type or "").strip().lower(),
        str(request_url or "").strip().lower(),
    ]
    source_text = " ".join(part for part in parts if part)

    if not source_text:
        return "Other"
    if "cashier" in source_text:
        return "Cashier App"
    if "ussd" in source_text:
        return "USSD"
    if any(token in source_text for token in ("mobile", "android", "ios")):
        return "Mobile App"
    if any(token in source_text for token in ("website", "web", "portal", "site")):
        return "Website"
    if "agent" in source_text:
        return "Agent App"
    if "api" in source_text:
        return "API"

    primary = str(generated_by or item_type or "Other").strip()
    if not primary:
        return "Other"
    return primary.replace("_", " ").title()


def _used_account_keys_for_window(
    collection,
    candidate_keys: list[str],
    window_start: datetime,
    window_end: datetime,
) -> set[str]:
    if not candidate_keys:
        return set()

    used_keys: set[str] = set()
    chunk_size = 4000
    for index in range(0, len(candidate_keys), chunk_size):
        chunk = candidate_keys[index:index + chunk_size]
        pipeline = [
            {"$addFields": {"txn_at": _transaction_date_expression()}},
            {
                "$match": {
                    "txn_at": {"$gte": window_start, "$lt": window_end},
                }
            },
            {
                "$project": {
                    "receiver_key": {
                        "$toLower": {
                            "$trim": {
                                "input": {
                                    "$toString": {"$ifNull": ["$receiver", ""]}
                                }
                            }
                        }
                    },
                }
            },
            {"$match": {"receiver_key": {"$in": chunk}}},
            {"$group": {"_id": "$receiver_key"}},
        ]
        for row in collection.aggregate(pipeline, allowDiskUse=True):
            key = _normalize_join_key(row.get("_id"))
            if key:
                used_keys.add(key)

    return used_keys


def build_adept_analytics(
    collection,
    settings: Settings,
) -> AdeptAnalyticsSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)
    previous_week_start = _as_naive_utc(previous_week_start) or previous_week_start
    current_week_start = _as_naive_utc(current_week_start) or current_week_start
    current_week_end = _as_naive_utc(current_week_end) or current_week_end
    current_week_end_display = current_week_end - timedelta(seconds=1)
    adept_collection = collection.database[settings.mongo_adept_collection]

    utility_accounts: list[dict[str, object]] = []
    utility_query = {
        "$and": [
            {
                "$expr": {
                    "$eq": [
                        {"$toUpper": {"$ifNull": ["$adept_services", ""]}},
                        "UTILITY",
                    ]
                }
            },
            {"created_at": {"$lt": current_week_end}},
        ]
    }
    projection = {
        "created_at": 1,
        "service_types": 1,
        "service": 1,
        "receiver": 1,
        "account_number": 1,
    }

    # Count total utility accounts (inception) - all records where adept_services = 'UTILITY'
    total_generated = adept_collection.count_documents(utility_query)

    for row in adept_collection.find(utility_query, projection):
        created_at = _coerce_datetime(row.get("created_at"))
        if created_at is None:
            continue

        service_text = str(row.get("service_types") or row.get("service") or "").strip().upper()
        join_key = _normalize_join_key(row.get("receiver") or row.get("account_number"))
        utility_accounts.append(
            {
                "created_at": created_at,
                "service_type": service_text,
                "join_key": join_key,
            }
        )
    
    # Split accounts by week for service counts
    prev_week_accounts = [
        account
        for account in utility_accounts
        if previous_week_start <= account["created_at"] < current_week_start
    ]
    current_week_accounts = [
        account
        for account in utility_accounts
        if current_week_start <= account["created_at"] < current_week_end
    ]

    # Power and TV counts for both weeks
    power_prev = sum(1 for account in prev_week_accounts if account["service_type"] == "POWER")
    tv_prev = sum(1 for account in prev_week_accounts if account["service_type"] == "TV")
    power_current = sum(1 for account in current_week_accounts if account["service_type"] == "POWER")
    tv_current = sum(1 for account in current_week_accounts if account["service_type"] == "TV")

    # Calculate WoW percentages for service accounts
    power_wow = _calculate_wow_percentage(power_prev, power_current)
    tv_wow = _calculate_wow_percentage(tv_prev, tv_current)

    # Active/Inactive accounts in 30-day windows
    unique_join_keys = sorted(
        {
            str(account["join_key"])
            for account in utility_accounts
            if str(account["join_key"])
        }
    )
    one_month_current = current_week_end - timedelta(days=30)
    one_month_previous = current_week_start - timedelta(days=30)
    
    active_keys_current = _used_account_keys_for_window(
        collection,
        unique_join_keys,
        one_month_current,
        current_week_end,
    )
    active_keys_previous = _used_account_keys_for_window(
        collection,
        unique_join_keys,
        one_month_previous,
        current_week_start,
    )

    active_current = sum(
        1
        for account in utility_accounts
        if str(account["join_key"]) and str(account["join_key"]) in active_keys_current
    )
    inactive_current = total_generated - active_current
    
    active_previous = sum(
        1
        for account in utility_accounts
        if str(account["join_key"]) and str(account["join_key"]) in active_keys_previous
    )
    inactive_previous = total_generated - active_previous

    active_wow = _calculate_wow_percentage(active_previous, active_current)
    inactive_wow = _calculate_wow_percentage(inactive_previous, inactive_current)

    # Used/Unused accounts in current week
    used_week_keys_current = _used_account_keys_for_window(
        collection,
        sorted(
            {
                str(account["join_key"])
                for account in current_week_accounts
                if str(account["join_key"])
            }
        ),
        current_week_start,
        current_week_end,
    )
    used_week_keys_previous = _used_account_keys_for_window(
        collection,
        sorted(
            {
                str(account["join_key"])
                for account in prev_week_accounts
                if str(account["join_key"])
            }
        ),
        previous_week_start,
        current_week_start,
    )

    used_current = sum(
        1
        for account in current_week_accounts
        if str(account["join_key"]) and str(account["join_key"]) in used_week_keys_current
    )
    unused_current = len(current_week_accounts) - used_current
    
    used_previous = sum(
        1
        for account in prev_week_accounts
        if str(account["join_key"]) and str(account["join_key"]) in used_week_keys_previous
    )
    unused_previous = len(prev_week_accounts) - used_previous

    used_wow = _calculate_wow_percentage(used_previous, used_current)
    unused_wow = _calculate_wow_percentage(unused_previous, unused_current)

    subtitle = (
        "Utility account performance | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y}"
    )

    metrics = {
        "Total Utility Accounts (Inception)": f"{total_generated:,}",
        "Number of Utility Account Power": f"{power_current:,} {power_wow}",
        "Number of Utility Account TV": f"{tv_current:,} {tv_wow}",
        "Active Utility Accounts (30D)": f"{active_current:,} {active_wow}",
        "Inactive Utility Accounts (30D)": f"{inactive_current:,} {inactive_wow}",
        "Used Utility Accounts (This Week)": f"{used_current:,} {used_wow}",
        "Unused Utility Accounts (This Week)": f"{unused_current:,} {unused_wow}",
    }

    return AdeptAnalyticsSlideData(
        subtitle=subtitle,
        metrics=metrics,
    )


def build_adept_account_source_this_week(
    collection,
    settings: Settings,
) -> AdeptSourceDistributionSlideData:
    adept_collection = collection.database[settings.mongo_adept_collection]
    _, current_week_start, current_week_end = _get_adept_week_bounds(adept_collection)

    current_week_end_display = current_week_end - timedelta(seconds=1)

    pipeline = [
        {
            "$match": {
                "created_at": {
                    "$gte": current_week_start,
                    "$lt": current_week_end,
                }
            }
        },
        {
            "$addFields": {
                "source": {
                    "$trim": {
                        "input": {
                            "$ifNull": [
                                {"$toString": "$generated_by"},
                                "",
                            ]
                        }
                    }
                }
            }
        },
        {
            "$group": {
                "_id": {
                    "$cond": [
                        {"$eq": ["$source", ""]},
                        "Unknown",
                        "$source",
                    ]
                },
                "count": {"$sum": 1},
            }
        },
        {"$sort": {"count": -1, "_id": 1}},
    ]

    source_counts: dict[str, int] = {
        str(row.get("_id") or "Unknown"): int(row.get("count") or 0)
        for row in adept_collection.aggregate(pipeline, allowDiskUse=True)
    }

    subtitle = (
        "Source of adept accounts generated this week | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y}"
    )

    if not source_counts:
        return AdeptSourceDistributionSlideData(
            subtitle=subtitle,
            categories=["No Data"],
            values=[0],
        )

    ranked_sources = sorted(
        source_counts.items(),
        key=lambda item: (item[1], item[0]),
        reverse=True,
    )
    return AdeptSourceDistributionSlideData(
        subtitle=subtitle,
        categories=[name for name, _ in ranked_sources],
        values=[count for _, count in ranked_sources],
    )


def build_adept_operational_kpis(
    collection,
    settings: Settings,
) -> AdeptOperationalKpiSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)
    previous_week_start = _as_naive_utc(previous_week_start) or previous_week_start
    current_week_start = _as_naive_utc(current_week_start) or current_week_start
    current_week_end = _as_naive_utc(current_week_end) or current_week_end

    # Get adept user set to match against
    adept_collection = collection.database[settings.mongo_adept_collection]
    adept_users: set[str] = set()
    for row in adept_collection.find(
        {
            "created_at": {"$gte": previous_week_start, "$lt": current_week_end}
        },
        {"user_id": 1}
    ):
        user_key = _normalize_join_key(row.get("user_id"))
        if user_key:
            adept_users.add(user_key)

    if not adept_users:
        # Return empty metrics if no adept users found
        current_week_end_display = current_week_end - timedelta(seconds=1)
        subtitle = (
            "Operational KPI snapshot | "
            f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y} "
            "vs previous week"
        )
        metrics = {
            "All Services Volume": f"{_format_currency(0.0)} ±0.0%",
            "All Services Count": f"{_format_count(0)} ±0.0%",
            "Channel Volume (All Channels)": f"{_format_currency(0.0)} ±0.0%",
            "Channel Count (All Channels)": f"{_format_count(0)} ±0.0%",
        }
        return AdeptOperationalKpiSlideData(
            subtitle=subtitle,
            metrics=metrics,
        )

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$addFields": {
                "user_key": _normalized_user_key_expression("user_id"),
            }
        },
        {
            "$match": {
                "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
                "user_key": {"$in": sorted(adept_users)},
            }
        },
        {
            "$project": {
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        True,
                        False,
                    ]
                },
                "amount_value": _amount_expression(),
                "is_success": {"$cond": [_success_condition(), 1, 0]},
                "service_name": {
                    "$toLower": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": [
                                        "$service",
                                        {"$ifNull": ["$util", ""]},
                                    ]
                                }
                            }
                        }
                    }
                },
                "channel_name": {
                    "$toLower": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": ["$platform", ""]
                                }
                            }
                        }
                    }
                },
                "provider_name": {
                    "$toLower": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": [
                                        "$provider",
                                        {"$ifNull": ["$util", ""]},
                                    ]
                                }
                            }
                        }
                    }
                },
            }
        },
        {
            "$project": {
                "is_current_week": 1,
                "amount_value": 1,
                "is_success": 1,
                "has_service": {"$cond": [{"$ne": ["$service_name", ""]}, 1, 0]},
                "has_channel": {"$cond": [{"$ne": ["$channel_name", ""]}, 1, 0]},
                "has_provider": {"$cond": [{"$ne": ["$provider_name", ""]}, 1, 0]},
            }
        },
        {
            "$group": {
                "_id": "$is_current_week",
                "service_volume": {
                    "$sum": {
                        "$cond": [{"$eq": ["$has_service", 1]}, "$amount_value", 0]
                    }
                },
                "service_count": {
                    "$sum": {"$cond": [{"$eq": ["$has_service", 1]}, 1, 0]}
                },
                "channel_volume": {
                    "$sum": {
                        "$cond": [{"$eq": ["$has_channel", 1]}, "$amount_value", 0]
                    }
                },
                "channel_count": {
                    "$sum": {"$cond": [{"$eq": ["$has_channel", 1]}, 1, 0]}
                },
            }
        },
    ]

    last_week = {
        "service_volume": 0.0,
        "service_count": 0,
        "channel_volume": 0.0,
        "channel_count": 0,
    }
    this_week = {
        "service_volume": 0.0,
        "service_count": 0,
        "channel_volume": 0.0,
        "channel_count": 0,
    }

    for row in collection.aggregate(pipeline, allowDiskUse=True):
        is_current_week = bool(row.get("_id", False))
        target = this_week if is_current_week else last_week
        target["service_volume"] = float(row.get("service_volume") or 0.0)
        target["service_count"] = int(row.get("service_count") or 0)
        target["channel_volume"] = float(row.get("channel_volume") or 0.0)
        target["channel_count"] = int(row.get("channel_count") or 0)
    current_week_end_display = current_week_end - timedelta(seconds=1)
    subtitle = (
        "Operational KPI snapshot | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y} "
        "vs previous week"
    )

    metrics = {
        "All Services Volume": (
            f"{_format_currency(this_week['service_volume'])} "
            f"{_percentage_change_text(this_week['service_volume'], last_week['service_volume'])}"
        ),
        "All Services Count": (
            f"{_format_count(this_week['service_count'])} "
            f"{_percentage_change_text(this_week['service_count'], last_week['service_count'])}"
        ),
        "Channel Volume (All Channels)": (
            f"{_format_currency(this_week['channel_volume'])} "
            f"{_percentage_change_text(this_week['channel_volume'], last_week['channel_volume'])}"
        ),
        "Channel Count (All Channels)": (
            f"{_format_count(this_week['channel_count'])} "
            f"{_percentage_change_text(this_week['channel_count'], last_week['channel_count'])}"
        ),
    }

    return AdeptOperationalKpiSlideData(
        subtitle=subtitle,
        metrics=metrics,
    )


def _build_adept_dimension_user_sets(
    adept_collection,
    start_at: datetime,
    end_at: datetime,
    field_name: str,
) -> tuple[dict[str, set[str]], dict[str, str]]:
    dimension_users: dict[str, set[str]] = {}
    dimension_labels: dict[str, str] = {}
    projection = {
        "created_at": 1,
        "user_id": 1,
        field_name: 1,
    }

    for row in adept_collection.find(
        {
            "created_at": {"$gte": start_at, "$lt": end_at},
        },
        projection,
    ):
        created_at = _coerce_datetime(row.get("created_at"))
        if created_at is None:
            continue

        user_key = _normalize_join_key(row.get("user_id"))
        if not user_key:
            continue

        raw_dimension = str(row.get(field_name) or "").strip()
        dimension_key = raw_dimension.lower() if raw_dimension else "unknown"
        dimension_label = raw_dimension.upper() if raw_dimension else "UNKNOWN"

        dimension_labels.setdefault(dimension_key, dimension_label)
        dimension_users.setdefault(dimension_key, set()).add(user_key)

    return dimension_users, dimension_labels


def _rates_from_adept_dimension_sets(
    collection,
    start_at: datetime,
    end_at: datetime,
    last_week_users: dict[str, set[str]],
    this_week_users: dict[str, set[str]],
    target_status: str,
) -> tuple[dict[str, float], dict[str, float]]:
    all_dimensions = set(last_week_users) | set(this_week_users)
    last_week_counts = {
        key: {"success": 0, "total": 0}
        for key in all_dimensions
    }
    this_week_counts = {
        key: {"success": 0, "total": 0}
        for key in all_dimensions
    }

    last_user_dimensions: dict[str, set[str]] = {}
    for dimension_key, user_ids in last_week_users.items():
        for user_id in user_ids:
            last_user_dimensions.setdefault(user_id, set()).add(dimension_key)

    this_user_dimensions: dict[str, set[str]] = {}
    for dimension_key, user_ids in this_week_users.items():
        for user_id in user_ids:
            this_user_dimensions.setdefault(user_id, set()).add(dimension_key)

    if not last_user_dimensions and not this_user_dimensions:
        return {}, {}

    relevant_user_keys = sorted(
        set(last_user_dimensions.keys()) | set(this_user_dimensions.keys())
    )
    if not relevant_user_keys:
        return {}, {}

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": start_at, "$lt": end_at},
            }
        },
        {
            "$project": {
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", start_at + timedelta(days=7)]},
                        True,
                        False,
                    ]
                },
                "user_key": _normalized_user_key_expression("user_id"),
                "status_text": {
                    "$toLower": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": ["$status", ""]
                                }
                            }
                        }
                    }
                },
            }
        },
        {
            "$match": {
                "user_key": {"$in": relevant_user_keys}
            }
        },
    ]

    for row in collection.aggregate(pipeline, allowDiskUse=True):
        user_key = _normalize_join_key(row.get("user_key"))
        if not user_key:
            continue

        is_success = str(row.get("status_text") or "") == target_status
        if bool(row.get("is_current_week", False)):
            dimensions = this_user_dimensions.get(user_key, set())
            target_counts = this_week_counts
        else:
            dimensions = last_user_dimensions.get(user_key, set())
            target_counts = last_week_counts

        for dimension_key in dimensions:
            target_counts[dimension_key]["total"] += 1
            if is_success:
                target_counts[dimension_key]["success"] += 1

    def _to_rates(counts: dict[str, dict[str, int]]) -> dict[str, float]:
        rates: dict[str, float] = {}
        for dimension_key, values in counts.items():
            total = values["total"]
            rates[dimension_key] = round((values["success"] / total) * 100, 1) if total else 0.0
        return rates

    return _to_rates(last_week_counts), _to_rates(this_week_counts)


def _build_adept_success_rate_breakdown(
    collection,
    settings: Settings,
    field_name: str,
    label: str,
    target_status: str,
    outcome_label: str,
) -> AdeptSuccessRateBreakdownSlideData:
    adept_collection = collection.database[settings.mongo_adept_collection]
    previous_week_start, current_week_start, current_week_end = _get_adept_week_bounds(
        adept_collection
    )

    last_week_users, last_week_labels = _build_adept_dimension_user_sets(
        adept_collection,
        previous_week_start,
        current_week_start,
        field_name,
    )
    this_week_users, this_week_labels = _build_adept_dimension_user_sets(
        adept_collection,
        current_week_start,
        current_week_end,
        field_name,
    )

    labels = {**last_week_labels, **this_week_labels}
    last_week_rates, this_week_rates = _rates_from_adept_dimension_sets(
        collection,
        previous_week_start,
        current_week_end,
        last_week_users,
        this_week_users,
        target_status,
    )

    categories_keys = sorted(
        labels,
        key=lambda key: (
            this_week_rates.get(key, 0.0),
            last_week_rates.get(key, 0.0),
            labels.get(key, key),
        ),
        reverse=True,
    )

    current_week_end_display = current_week_end - timedelta(seconds=1)
    subtitle = (
        f"Adept {outcome_label} rate by {label} | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y} "
        "vs previous week"
    )

    if not categories_keys:
        return AdeptSuccessRateBreakdownSlideData(
            subtitle=subtitle,
            categories=["NO DATA"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    return AdeptSuccessRateBreakdownSlideData(
        subtitle=subtitle,
        categories=[labels.get(key, key.upper()) for key in categories_keys],
        last_week_values=[last_week_rates.get(key, 0.0) for key in categories_keys],
        this_week_values=[this_week_rates.get(key, 0.0) for key in categories_keys],
    )


def build_adept_success_rate_by_channel(
    collection,
    settings: Settings,
) -> AdeptSuccessRateBreakdownSlideData:
    return _build_adept_success_rate_breakdown(
        collection,
        settings,
        field_name="platform",
        label="channel",
        target_status="fulfilled",
        outcome_label="success",
    )


def build_adept_success_rate_by_provider(
    collection,
    settings: Settings,
) -> AdeptSuccessRateBreakdownSlideData:
    return _build_adept_success_rate_breakdown(
        collection,
        settings,
        field_name="provider",
        label="provider",
        target_status="fulfilled",
        outcome_label="success",
    )


def build_adept_failure_rate_by_channel(
    collection,
    settings: Settings,
) -> AdeptSuccessRateBreakdownSlideData:
    return _build_adept_success_rate_breakdown(
        collection,
        settings,
        field_name="platform",
        label="channel",
        target_status="failed",
        outcome_label="failure",
    )


def build_adept_failure_rate_by_provider(
    collection,
    settings: Settings,
) -> AdeptSuccessRateBreakdownSlideData:
    return _build_adept_success_rate_breakdown(
        collection,
        settings,
        field_name="provider",
        label="provider",
        target_status="failed",
        outcome_label="failure",
    )


def build_service_volume_by_service(
    collection,
) -> ServiceVolumeByServiceSlideData:
    """Volume (amount) per service, last week vs this week, sorted by this-week volume desc."""
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)
    previous_week_start = _as_naive_utc(previous_week_start) or previous_week_start
    current_week_start = _as_naive_utc(current_week_start) or current_week_start
    current_week_end = _as_naive_utc(current_week_end) or current_week_end

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
            }
        },
        {
            "$project": {
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        True,
                        False,
                    ]
                },
                "amount_value": _amount_expression(),
                "service_name": {
                    "$toLower": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": [
                                        "$service",
                                        {"$ifNull": ["$util", "unknown"]},
                                    ]
                                }
                            }
                        }
                    }
                },
            }
        },
        {
            "$match": {"service_name": {"$ne": ""}}
        },
        {
            "$group": {
                "_id": {
                    "service": "$service_name",
                    "is_current_week": "$is_current_week",
                },
                "volume": {"$sum": "$amount_value"},
            }
        },
        {
            "$group": {
                "_id": "$_id.service",
                "last_week_volume": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", False]},
                            "$volume",
                            0,
                        ]
                    }
                },
                "this_week_volume": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", True]},
                            "$volume",
                            0,
                        ]
                    }
                },
            }
        },
        {"$sort": {"this_week_volume": -1}},
        {"$limit": 15},
    ]

    rows = list(collection.aggregate(pipeline, allowDiskUse=True))

    if not rows:
        return ServiceVolumeByServiceSlideData(
            subtitle="No service volume data available",
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    categories = []
    last_week_values = []
    this_week_values = []
    for row in rows:
        svc = (row.get("_id") or "unknown").title()
        categories.append(svc)
        last_week_values.append(float(row.get("last_week_volume") or 0.0))
        this_week_values.append(float(row.get("this_week_volume") or 0.0))

    current_week_end_display = current_week_end - timedelta(seconds=1)
    subtitle = (
        f"Volume by service | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y} "
        "vs previous week"
    )

    return ServiceVolumeByServiceSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_service_count_by_service(
    collection,
) -> ServiceCountByServiceSlideData:
    """Transaction count per service, last week vs this week, sorted by this-week count desc."""
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)
    previous_week_start = _as_naive_utc(previous_week_start) or previous_week_start
    current_week_start = _as_naive_utc(current_week_start) or current_week_start
    current_week_end = _as_naive_utc(current_week_end) or current_week_end

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
            }
        },
        {
            "$project": {
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        True,
                        False,
                    ]
                },
                "service_name": {
                    "$toLower": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": [
                                        "$service",
                                        {"$ifNull": ["$util", "unknown"]},
                                    ]
                                }
                            }
                        }
                    }
                },
            }
        },
        {
            "$match": {"service_name": {"$ne": ""}}
        },
        {
            "$group": {
                "_id": {
                    "service": "$service_name",
                    "is_current_week": "$is_current_week",
                },
                "txn_count": {"$sum": 1},
            }
        },
        {
            "$group": {
                "_id": "$_id.service",
                "last_week_count": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", False]},
                            "$txn_count",
                            0,
                        ]
                    }
                },
                "this_week_count": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", True]},
                            "$txn_count",
                            0,
                        ]
                    }
                },
            }
        },
        {"$sort": {"this_week_count": -1}},
        {"$limit": 15},
    ]

    rows = list(collection.aggregate(pipeline, allowDiskUse=True))

    if not rows:
        return ServiceCountByServiceSlideData(
            subtitle="No service count data available",
            categories=["No Data"],
            last_week_values=[0],
            this_week_values=[0],
        )

    categories = []
    last_week_values = []
    this_week_values = []
    for row in rows:
        svc = (row.get("_id") or "unknown").title()
        categories.append(svc)
        last_week_values.append(int(row.get("last_week_count") or 0))
        this_week_values.append(int(row.get("this_week_count") or 0))

    current_week_end_display = current_week_end - timedelta(seconds=1)
    subtitle = (
        f"Transaction count by service | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y} "
        "vs previous week"
    )

    return ServiceCountByServiceSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def _cashier_snapshot_ids(
    cashier_collection,
    snapshot_end: datetime,
) -> set[str]:
    ids: set[str] = set()
    for row in cashier_collection.find(
        {},
        {"cashier_id": 1, "createdAt": 1, "created_at": 1},
    ):
        cashier_id = _normalize_join_key(row.get("cashier_id"))
        if not cashier_id:
            continue
        created_at = _coerce_datetime(row.get("createdAt") or row.get("created_at"))
        if created_at is None or created_at < snapshot_end:
            ids.add(cashier_id)
    return ids


def _all_cashier_ids(cashier_collection) -> set[str]:
    ids: set[str] = set()
    for row in cashier_collection.find({}, {"cashier_id": 1}):
        cashier_id = _normalize_join_key(row.get("cashier_id"))
        if cashier_id:
            ids.add(cashier_id)
    return ids


def _get_adept_week_bounds(
    adept_collection,
) -> tuple[datetime, datetime, datetime]:
    """Derive week bounds from the latest created_at in adept_account_items."""
    latest_row = adept_collection.find_one(
        {"created_at": {"$exists": True, "$ne": None}},
        {"created_at": 1},
        sort=[("created_at", -1)],
    )
    if latest_row is not None:
        latest = _coerce_datetime(latest_row.get("created_at"))
        latest = _as_naive_utc(latest) or latest if latest else None
    else:
        latest = None

    if latest is None:
        from datetime import timezone as _tz
        latest = datetime.now(_tz.utc).replace(tzinfo=None)

    current_week_start = latest - timedelta(days=latest.weekday())
    current_week_start = current_week_start.replace(hour=0, minute=0, second=0, microsecond=0)
    current_week_end = current_week_start + timedelta(days=7)
    previous_week_start = current_week_start - timedelta(days=7)
    return previous_week_start, current_week_start, current_week_end


def _get_cashier_week_bounds(
    collection,
    cashier_ids: set[str],
) -> tuple[datetime, datetime, datetime]:
    if not cashier_ids:
        return _get_week_bounds(collection)

    latest_rows = list(
        collection.aggregate(
            [
                {"$addFields": {"txn_at": _transaction_date_expression()}},
                {
                    "$project": {
                        "txn_at": 1,
                        "user_key": _normalized_user_key_expression("user_id"),
                    }
                },
                {
                    "$match": {
                        "txn_at": {"$ne": None},
                        "user_key": {"$in": sorted(cashier_ids)},
                    }
                },
                {"$sort": {"txn_at": -1}},
                {"$limit": 1},
            ],
            allowDiskUse=True,
        )
    )

    if not latest_rows:
        return _get_week_bounds(collection)

    latest = latest_rows[0]["txn_at"]
    latest = _as_naive_utc(latest) or latest
    current_week_start = latest - timedelta(days=latest.weekday())
    current_week_start = current_week_start.replace(hour=0, minute=0, second=0, microsecond=0)
    current_week_end = current_week_start + timedelta(days=7)
    previous_week_start = current_week_start - timedelta(days=7)
    return previous_week_start, current_week_start, current_week_end


def _cashier_active_days_by_week(
    collection,
    cashier_ids: set[str],
    window_start: datetime,
    window_end: datetime,
) -> dict[str, int]:
    if not cashier_ids:
        return {}

    active_days: dict[str, int] = {}
    sorted_ids = sorted(cashier_ids)
    chunk_size = 3000

    for index in range(0, len(sorted_ids), chunk_size):
        chunk = sorted_ids[index:index + chunk_size]
        pipeline = [
            {"$addFields": {"txn_at": _transaction_date_expression()}},
            {
                "$match": {
                    "txn_at": {"$gte": window_start, "$lt": window_end},
                }
            },
            {
                "$project": {
                    "user_key": _normalized_user_key_expression("user_id"),
                    "txn_day": {
                        "$dateToString": {
                            "format": "%Y-%m-%d",
                            "date": "$txn_at",
                        }
                    },
                }
            },
            {"$match": {"user_key": {"$in": chunk}}},
            {"$group": {"_id": {"user_key": "$user_key", "txn_day": "$txn_day"}}},
            {"$group": {"_id": "$_id.user_key", "days": {"$sum": 1}}},
        ]

        for row in collection.aggregate(pipeline, allowDiskUse=True):
            user_key = _normalize_join_key(row.get("_id"))
            if user_key:
                active_days[user_key] = int(row.get("days") or 0)

    return active_days


def _cashier_pending_by_week(
    collection,
    cashier_ids: set[str],
    window_start: datetime,
    window_end: datetime,
) -> set[str]:
    if not cashier_ids:
        return set()

    pending_ids: set[str] = set()
    sorted_ids = sorted(cashier_ids)
    chunk_size = 3000

    for index in range(0, len(sorted_ids), chunk_size):
        chunk = sorted_ids[index:index + chunk_size]
        pipeline = [
            {"$addFields": {"txn_at": _transaction_date_expression()}},
            {
                "$match": {
                    "txn_at": {"$gte": window_start, "$lt": window_end},
                }
            },
            {
                "$project": {
                    "user_key": _normalized_user_key_expression("user_id"),
                    "status_key": {
                        "$toLower": {
                            "$trim": {
                                "input": {
                                    "$toString": {
                                        "$ifNull": ["$status", ""]
                                    }
                                }
                            }
                        }
                    },
                }
            },
            {
                "$match": {
                    "user_key": {"$in": chunk},
                    "status_key": "pending",
                }
            },
            {"$group": {"_id": "$user_key"}},
        ]

        for row in collection.aggregate(pipeline, allowDiskUse=True):
            user_key = _normalize_join_key(row.get("_id"))
            if user_key:
                pending_ids.add(user_key)

    return pending_ids


def build_cashier_remittance_kpis(
    collection,
    cashier_collection,
) -> CashierRemittanceKpiSlideData:
    all_cashier_ids = _all_cashier_ids(cashier_collection)
    previous_week_start, current_week_start, current_week_end = _get_cashier_week_bounds(
        collection,
        all_cashier_ids,
    )
    previous_week_start = _as_naive_utc(previous_week_start) or previous_week_start
    current_week_start = _as_naive_utc(current_week_start) or current_week_start
    current_week_end = _as_naive_utc(current_week_end) or current_week_end

    cashiers_previous = _cashier_snapshot_ids(cashier_collection, current_week_start)
    cashiers_current = _cashier_snapshot_ids(cashier_collection, current_week_end)

    current_days = _cashier_active_days_by_week(
        collection,
        cashiers_current,
        current_week_start,
        current_week_end,
    )
    previous_days = _cashier_active_days_by_week(
        collection,
        cashiers_previous,
        previous_week_start,
        current_week_start,
    )

    active_current = sum(1 for cashier_id in cashiers_current if current_days.get(cashier_id, 0) >= 5)
    active_previous = sum(1 for cashier_id in cashiers_previous if previous_days.get(cashier_id, 0) >= 5)
    inactive_current = max(0, len(cashiers_current) - active_current)
    inactive_previous = max(0, len(cashiers_previous) - active_previous)

    pending_current = len(
        _cashier_pending_by_week(
            collection,
            cashiers_current,
            current_week_start,
            current_week_end,
        )
    )
    pending_previous = len(
        _cashier_pending_by_week(
            collection,
            cashiers_previous,
            previous_week_start,
            current_week_start,
        )
    )

    current_week_end_display = current_week_end - timedelta(seconds=1)
    subtitle = (
        "Cashier remittance KPI snapshot | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y} "
        "vs previous week"
    )

    metrics = {
        "Total Cashiers (Inception)": (
            f"{_format_count(len(cashiers_current))} "
            f"{_percentage_change_text(len(cashiers_current), len(cashiers_previous))}"
        ),
        "Active Cashiers (>=5 Days)": (
            f"{_format_count(active_current)} "
            f"{_percentage_change_text(active_current, active_previous)}"
        ),
        "Inactive Cashiers (<5 Days)": (
            f"{_format_count(inactive_current)} "
            f"{_percentage_change_text(inactive_current, inactive_previous)}"
        ),
        "Cashiers with Pending Remittance": (
            f"{_format_count(pending_current)} "
            f"{_percentage_change_text(pending_current, pending_previous)}"
        ),
    }

    return CashierRemittanceKpiSlideData(
        subtitle=subtitle,
        metrics=metrics,
    )


def build_cashier_total_transaction_volume_by_service(
    collection,
    cashier_collection,
) -> ServiceVolumeByServiceSlideData:
    cashier_ids = _all_cashier_ids(cashier_collection)
    previous_week_start, current_week_start, current_week_end = _get_cashier_week_bounds(
        collection,
        cashier_ids,
    )
    previous_week_start = _as_naive_utc(previous_week_start) or previous_week_start
    current_week_start = _as_naive_utc(current_week_start) or current_week_start
    current_week_end = _as_naive_utc(current_week_end) or current_week_end

    if not cashier_ids:
        return ServiceVolumeByServiceSlideData(
            subtitle="No cashier transaction volume data available",
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
            }
        },
        {
            "$project": {
                "txn_at": 1,
                "amount_value": _amount_expression(),
                "user_key": _normalized_user_key_expression("user_id"),
                "service_name": {
                    "$toLower": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": [
                                        "$service",
                                        {"$ifNull": ["$util", "unknown"]},
                                    ]
                                }
                            }
                        }
                    }
                },
            }
        },
        {
            "$match": {
                "user_key": {"$in": sorted(cashier_ids)},
                "service_name": {"$ne": ""},
            }
        },
        {
            "$project": {
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        True,
                        False,
                    ]
                },
                "amount_value": 1,
                "service_name": 1,
            }
        },
        {
            "$group": {
                "_id": {
                    "service": "$service_name",
                    "is_current_week": "$is_current_week",
                },
                "volume": {"$sum": "$amount_value"},
            }
        },
        {
            "$group": {
                "_id": "$_id.service",
                "last_week_volume": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", False]},
                            "$volume",
                            0,
                        ]
                    }
                },
                "this_week_volume": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", True]},
                            "$volume",
                            0,
                        ]
                    }
                },
            }
        },
        {"$sort": {"this_week_volume": -1}},
        {"$limit": 15},
    ]

    rows = list(collection.aggregate(pipeline, allowDiskUse=True))
    if not rows:
        return ServiceVolumeByServiceSlideData(
            subtitle="No cashier transaction volume data available",
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    categories: list[str] = []
    last_week_values: list[float] = []
    this_week_values: list[float] = []
    for row in rows:
        categories.append(str(row.get("_id") or "unknown").title())
        last_week_values.append(float(row.get("last_week_volume") or 0.0))
        this_week_values.append(float(row.get("this_week_volume") or 0.0))

    current_week_end_display = current_week_end - timedelta(seconds=1)
    subtitle = (
        f"Cashier transaction volume by service | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y} "
        "vs previous week"
    )

    return ServiceVolumeByServiceSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_cashier_total_transaction_count_by_service(
    collection,
    cashier_collection,
) -> ServiceCountByServiceSlideData:
    cashier_ids = _all_cashier_ids(cashier_collection)
    previous_week_start, current_week_start, current_week_end = _get_cashier_week_bounds(
        collection,
        cashier_ids,
    )
    previous_week_start = _as_naive_utc(previous_week_start) or previous_week_start
    current_week_start = _as_naive_utc(current_week_start) or current_week_start
    current_week_end = _as_naive_utc(current_week_end) or current_week_end

    if not cashier_ids:
        return ServiceCountByServiceSlideData(
            subtitle="No cashier transaction count data available",
            categories=["No Data"],
            last_week_values=[0],
            this_week_values=[0],
        )

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
            }
        },
        {
            "$project": {
                "txn_at": 1,
                "user_key": _normalized_user_key_expression("user_id"),
                "service_name": {
                    "$toLower": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": [
                                        "$service",
                                        {"$ifNull": ["$util", "unknown"]},
                                    ]
                                }
                            }
                        }
                    }
                },
            }
        },
        {
            "$match": {
                "user_key": {"$in": sorted(cashier_ids)},
                "service_name": {"$ne": ""},
            }
        },
        {
            "$project": {
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        True,
                        False,
                    ]
                },
                "service_name": 1,
            }
        },
        {
            "$group": {
                "_id": {
                    "service": "$service_name",
                    "is_current_week": "$is_current_week",
                },
                "txn_count": {"$sum": 1},
            }
        },
        {
            "$group": {
                "_id": "$_id.service",
                "last_week_count": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", False]},
                            "$txn_count",
                            0,
                        ]
                    }
                },
                "this_week_count": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", True]},
                            "$txn_count",
                            0,
                        ]
                    }
                },
            }
        },
        {"$sort": {"this_week_count": -1}},
        {"$limit": 15},
    ]

    rows = list(collection.aggregate(pipeline, allowDiskUse=True))
    if not rows:
        return ServiceCountByServiceSlideData(
            subtitle="No cashier transaction count data available",
            categories=["No Data"],
            last_week_values=[0],
            this_week_values=[0],
        )

    categories: list[str] = []
    last_week_values: list[int] = []
    this_week_values: list[int] = []
    for row in rows:
        categories.append(str(row.get("_id") or "unknown").title())
        last_week_values.append(int(row.get("last_week_count") or 0))
        this_week_values.append(int(row.get("this_week_count") or 0))

    current_week_end_display = current_week_end - timedelta(seconds=1)
    subtitle = (
        f"Cashier transaction count by service | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y} "
        "vs previous week"
    )

    return ServiceCountByServiceSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def _cashier_display_names(cashier_collection) -> dict[str, str]:
    names: dict[str, str] = {}
    for row in cashier_collection.find({}, {"cashier_id": 1, "cashier_name": 1}):
        cashier_id = _normalize_join_key(row.get("cashier_id"))
        if not cashier_id:
            continue
        raw_name = str(row.get("cashier_name") or "").strip()
        if raw_name:
            names[cashier_id] = raw_name
    return names


def _build_cashier_performance_ranking(
    collection,
    cashier_collection,
    metric: str,
    order: str,
) -> CashierPerformanceRankingSlideData:
    cashier_ids = _all_cashier_ids(cashier_collection)
    previous_week_start, current_week_start, current_week_end = _get_cashier_week_bounds(
        collection,
        cashier_ids,
    )
    previous_week_start = _as_naive_utc(previous_week_start) or previous_week_start
    current_week_start = _as_naive_utc(current_week_start) or current_week_start
    current_week_end = _as_naive_utc(current_week_end) or current_week_end

    cashier_names = _cashier_display_names(cashier_collection)

    if not cashier_ids:
        return CashierPerformanceRankingSlideData(
            subtitle="No cashier performance data available",
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    metric_expr = _amount_expression() if metric == "volume" else {"$literal": 1}
    rank_field = "this_week_value"
    sort_dir = -1 if order == "top" else 1

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
            }
        },
        {
            "$project": {
                "txn_at": 1,
                "metric_value": metric_expr,
                "cashier_key": _normalized_user_key_expression("user_id"),
            }
        },
        {"$match": {"cashier_key": {"$in": sorted(cashier_ids)}}},
        {
            "$project": {
                "cashier_key": 1,
                "metric_value": 1,
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        True,
                        False,
                    ]
                },
            }
        },
        {
            "$group": {
                "_id": {
                    "cashier": "$cashier_key",
                    "is_current_week": "$is_current_week",
                },
                "value": {"$sum": "$metric_value"},
            }
        },
        {
            "$group": {
                "_id": "$_id.cashier",
                "last_week_value": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", False]},
                            "$value",
                            0,
                        ]
                    }
                },
                "this_week_value": {
                    "$sum": {
                        "$cond": [
                            {"$eq": ["$_id.is_current_week", True]},
                            "$value",
                            0,
                        ]
                    }
                },
            }
        },
        {
            "$project": {
                "cashier_id": "$_id",
                "last_week_value": 1,
                "this_week_value": 1,
                "rank_value": {"$ifNull": [f"${rank_field}", 0]},
            }
        },
        {"$sort": {"rank_value": sort_dir, "cashier_id": 1}},
        {"$limit": 10},
    ]

    rows = list(collection.aggregate(pipeline, allowDiskUse=True))
    if not rows:
        return CashierPerformanceRankingSlideData(
            subtitle="No cashier performance data available",
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    categories: list[str] = []
    last_week_values: list[float] = []
    this_week_values: list[float] = []
    for row in rows:
        cashier_id = _normalize_join_key(row.get("cashier_id"))
        display_name = cashier_names.get(cashier_id) or cashier_id
        categories.append(display_name)
        last_week_values.append(float(row.get("last_week_value") or 0.0))
        this_week_values.append(float(row.get("this_week_value") or 0.0))

    current_week_end_display = current_week_end - timedelta(seconds=1)
    rank_text = "Top 10" if order == "top" else "Bottom 10"
    metric_text = "volume" if metric == "volume" else "count"
    subtitle = (
        f"{rank_text} cashiers by {metric_text} | "
        f"{current_week_start:%d %b %Y} to {current_week_end_display:%d %b %Y} "
        "vs previous week"
    )

    return CashierPerformanceRankingSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_top_10_cashiers_by_volume(
    collection,
    cashier_collection,
) -> CashierPerformanceRankingSlideData:
    return _build_cashier_performance_ranking(
        collection,
        cashier_collection,
        metric="volume",
        order="top",
    )


def build_top_10_cashiers_by_count(
    collection,
    cashier_collection,
) -> CashierPerformanceRankingSlideData:
    return _build_cashier_performance_ranking(
        collection,
        cashier_collection,
        metric="count",
        order="top",
    )


def build_bottom_10_cashiers_by_volume(
    collection,
    cashier_collection,
) -> CashierPerformanceRankingSlideData:
    return _build_cashier_performance_ranking(
        collection,
        cashier_collection,
        metric="volume",
        order="bottom",
    )


def build_bottom_10_cashiers_by_count(
    collection,
    cashier_collection,
) -> CashierPerformanceRankingSlideData:
    return _build_cashier_performance_ranking(
        collection,
        cashier_collection,
        metric="count",
        order="bottom",
    )


def _get_sub_user_week_bounds(
    collection,
    sub_user_merchant_ids: set[str],
) -> tuple[datetime, datetime, datetime]:
    """
    Derive week bounds from the latest transaction among sub-user merchants.
    Falls back to global week bounds when no sub-user transactions exist.
    """
    if not sub_user_merchant_ids:
        return _get_week_bounds(collection)

    latest_rows = list(
        collection.aggregate(
            [
                {"$addFields": {"txn_at": _transaction_date_expression()}},
                {
                    "$project": {
                        "txn_at": 1,
                        "merchant_id": {
                            "$toLower": {
                                "$trim": {
                                    "input": {
                                        "$toString": {"$ifNull": ["$merchant_id", ""]}
                                    }
                                }
                            }
                        },
                    }
                },
                {
                    "$match": {
                        "txn_at": {"$ne": None},
                        "merchant_id": {"$in": list(sub_user_merchant_ids)},
                    }
                },
                {"$sort": {"txn_at": -1}},
                {"$limit": 1},
            ],
            allowDiskUse=True,
        )
    )

    if not latest_rows:
        return _get_week_bounds(collection)

    latest = latest_rows[0]["txn_at"]
    current_week_start = latest - timedelta(days=latest.weekday())
    current_week_start = current_week_start.replace(hour=0, minute=0, second=0, microsecond=0)
    current_week_end = current_week_start + timedelta(days=7)
    previous_week_start = current_week_start - timedelta(days=7)
    return previous_week_start, current_week_start, current_week_end


def build_sub_user_service_volume_growth(
    collection,
    settings: Settings,
) -> SubUserServiceVolumeSlideData:
    """
    Total volume (amount) by service for sub-users, last week vs this week.

    Join strategy:
      1) MySQL merchant_users -> distinct merchant_id where user_category='sub-user'
      2) Mongo transactions   -> aggregate service volume for those merchant_ids
         within [previous_week_start, current_week_end)
    """
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    sub_user_merchant_ids = _fetch_sub_user_merchant_ids(settings)
    previous_week_start, current_week_start, current_week_end = _get_sub_user_week_bounds(
        collection,
        sub_user_merchant_ids,
    )

    subtitle = (
        "Total amount by service for users | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    if not sub_user_merchant_ids:
        return SubUserServiceVolumeSlideData(
            subtitle=subtitle,
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    # Chunk merchant-id filtering to keep Mongo $in payloads bounded.
    service_totals: dict[str, dict[str, float]] = {}
    merchant_id_list = list(sub_user_merchant_ids)
    chunk_size = 4000

    for index in range(0, len(merchant_id_list), chunk_size):
        chunk = merchant_id_list[index:index + chunk_size]

        pipeline = [
            {"$addFields": {"txn_at": _transaction_date_expression()}},
            {
                "$match": {
                    "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
                }
            },
            {
                "$project": {
                    "period": {
                        "$cond": [
                            {"$gte": ["$txn_at", current_week_start]},
                            "this_week",
                            "last_week",
                        ]
                    },
                    "merchant_id": {
                        "$toLower": {
                            "$trim": {
                                "input": {"$toString": {"$ifNull": ["$merchant_id", ""]}}
                            }
                        }
                    },
                    "service": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": [
                                        "$service",
                                        {
                                            "$ifNull": [
                                                "$util",
                                                {"$ifNull": ["$provider", "Unknown"]},
                                            ]
                                        },
                                    ]
                                }
                            }
                        }
                    },
                    "amount_value": _amount_expression(),
                }
            },
            {
                "$match": {
                    "merchant_id": {"$in": chunk},
                    "service": {"$ne": ""},
                }
            },
            {
                "$group": {
                    "_id": {
                        "service": "$service",
                        "period": "$period",
                    },
                    "total_amount": {"$sum": "$amount_value"},
                }
            },
        ]

        for row in collection.aggregate(pipeline, allowDiskUse=True):
            key = row.get("_id") or {}
            service = str(key.get("service") or "Unknown").strip()
            period = str(key.get("period") or "last_week")
            total_amount = float(row.get("total_amount") or 0.0)
            if not service:
                continue
            if service not in service_totals:
                service_totals[service] = {"last_week": 0.0, "this_week": 0.0}
            if period == "this_week":
                service_totals[service]["this_week"] += total_amount
            else:
                service_totals[service]["last_week"] += total_amount

    ranked_services = sorted(
        service_totals.items(),
        key=lambda item: (item[1]["this_week"], item[1]["last_week"], item[0]),
        reverse=True,
    )

    if not ranked_services:
        return SubUserServiceVolumeSlideData(
            subtitle=subtitle,
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    categories = [name for name, _ in ranked_services]
    last_week_values = [round(values["last_week"], 2) for _, values in ranked_services]
    this_week_values = [round(values["this_week"], 2) for _, values in ranked_services]

    return SubUserServiceVolumeSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_sub_user_service_transaction_count_growth(
    collection,
    settings: Settings,
) -> SubUserServiceVolumeSlideData:
    """
    Total transaction count by service for sub-users, last week vs this week.
    """
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    sub_user_merchant_ids = _fetch_sub_user_merchant_ids(settings)
    previous_week_start, current_week_start, current_week_end = _get_sub_user_week_bounds(
        collection,
        sub_user_merchant_ids,
    )

    subtitle = (
        "Total transaction count by service for users | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    if not sub_user_merchant_ids:
        return SubUserServiceVolumeSlideData(
            subtitle=subtitle,
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    service_totals: dict[str, dict[str, float]] = {}
    merchant_id_list = list(sub_user_merchant_ids)
    chunk_size = 4000

    for index in range(0, len(merchant_id_list), chunk_size):
        chunk = merchant_id_list[index:index + chunk_size]

        pipeline = [
            {"$addFields": {"txn_at": _transaction_date_expression()}},
            {
                "$match": {
                    "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
                }
            },
            {
                "$project": {
                    "period": {
                        "$cond": [
                            {"$gte": ["$txn_at", current_week_start]},
                            "this_week",
                            "last_week",
                        ]
                    },
                    "merchant_id": {
                        "$toLower": {
                            "$trim": {
                                "input": {"$toString": {"$ifNull": ["$merchant_id", ""]}}
                            }
                        }
                    },
                    "service": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": [
                                        "$service",
                                        {
                                            "$ifNull": [
                                                "$util",
                                                {"$ifNull": ["$provider", "Unknown"]},
                                            ]
                                        },
                                    ]
                                }
                            }
                        }
                    },
                }
            },
            {
                "$match": {
                    "merchant_id": {"$in": chunk},
                    "service": {"$ne": ""},
                }
            },
            {
                "$group": {
                    "_id": {
                        "service": "$service",
                        "period": "$period",
                    },
                    "total_count": {"$sum": 1},
                }
            },
        ]

        for row in collection.aggregate(pipeline, allowDiskUse=True):
            key = row.get("_id") or {}
            service = str(key.get("service") or "Unknown").strip()
            period = str(key.get("period") or "last_week")
            total_count = float(row.get("total_count") or 0.0)
            if not service:
                continue
            if service not in service_totals:
                service_totals[service] = {"last_week": 0.0, "this_week": 0.0}
            if period == "this_week":
                service_totals[service]["this_week"] += total_count
            else:
                service_totals[service]["last_week"] += total_count

    ranked_services = sorted(
        service_totals.items(),
        key=lambda item: (item[1]["this_week"], item[1]["last_week"], item[0]),
        reverse=True,
    )

    if not ranked_services:
        return SubUserServiceVolumeSlideData(
            subtitle=subtitle,
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    categories = [name for name, _ in ranked_services]
    last_week_values = [round(values["last_week"], 0) for _, values in ranked_services]
    this_week_values = [round(values["this_week"], 0) for _, values in ranked_services]

    return SubUserServiceVolumeSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_top_active_users_by_volume(
    collection,
    settings: Settings,
    limit: int = 10,
) -> SubUserServiceVolumeSlideData:
    """
    Top active users by total volume for sub-user merchants (last week vs this week).

    X-axis uses business_name from MongoDB as requested.
    """
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    sub_user_merchant_ids = _fetch_sub_user_merchant_ids(settings)
    previous_week_start, current_week_start, current_week_end = _get_sub_user_week_bounds(
        collection,
        sub_user_merchant_ids,
    )

    subtitle = (
        f"Top {limit} active users by total amount | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    if not sub_user_merchant_ids:
        return SubUserServiceVolumeSlideData(
            subtitle=subtitle,
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    user_totals: dict[str, dict[str, float]] = {}
    merchant_id_list = list(sub_user_merchant_ids)
    chunk_size = 4000

    for index in range(0, len(merchant_id_list), chunk_size):
        chunk = merchant_id_list[index:index + chunk_size]

        pipeline = [
            {"$addFields": {"txn_at": _transaction_date_expression()}},
            {
                "$match": {
                    "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
                }
            },
            {
                "$project": {
                    "period": {
                        "$cond": [
                            {"$gte": ["$txn_at", current_week_start]},
                            "this_week",
                            "last_week",
                        ]
                    },
                    "merchant_id": {
                        "$toLower": {
                            "$trim": {
                                "input": {"$toString": {"$ifNull": ["$merchant_id", ""]}}
                            }
                        }
                    },
                    "business_name": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": ["$business_name", "$merchant_id"]
                                }
                            }
                        }
                    },
                    "amount_value": _amount_expression(),
                }
            },
            {
                "$match": {
                    "merchant_id": {"$in": chunk},
                }
            },
            {
                "$group": {
                    "_id": {
                        "business_name": "$business_name",
                        "period": "$period",
                    },
                    "total_amount": {"$sum": "$amount_value"},
                }
            },
        ]

        for row in collection.aggregate(pipeline, allowDiskUse=True):
            key = row.get("_id") or {}
            business_name = str(key.get("business_name") or "").strip()
            period = str(key.get("period") or "last_week")
            total_amount = float(row.get("total_amount") or 0.0)
            if not business_name:
                continue
            if business_name not in user_totals:
                user_totals[business_name] = {"last_week": 0.0, "this_week": 0.0}
            if period == "this_week":
                user_totals[business_name]["this_week"] += total_amount
            else:
                user_totals[business_name]["last_week"] += total_amount

    ranked_users = sorted(
        user_totals.items(),
        key=lambda item: (item[1]["this_week"], item[1]["last_week"], item[0]),
        reverse=True,
    )[:limit]

    if not ranked_users:
        return SubUserServiceVolumeSlideData(
            subtitle=subtitle,
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    categories = [name for name, _ in ranked_users]
    last_week_values = [round(values["last_week"], 2) for _, values in ranked_users]
    this_week_values = [round(values["this_week"], 2) for _, values in ranked_users]

    return SubUserServiceVolumeSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_top_active_users_by_count(
    collection,
    settings: Settings,
    limit: int = 10,
) -> SubUserServiceVolumeSlideData:
    """
    Top active users by transaction count for user (last week vs this week).

    X-axis uses business_name from MongoDB.
    """
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    sub_user_merchant_ids = _fetch_sub_user_merchant_ids(settings)
    previous_week_start, current_week_start, current_week_end = _get_sub_user_week_bounds(
        collection,
        sub_user_merchant_ids,
    )

    subtitle = (
        f"Top {limit} active users by transaction count | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    if not sub_user_merchant_ids:
        return SubUserServiceVolumeSlideData(
            subtitle=subtitle,
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    user_counts: dict[str, dict[str, float]] = {}
    merchant_id_list = list(sub_user_merchant_ids)
    chunk_size = 4000

    for index in range(0, len(merchant_id_list), chunk_size):
        chunk = merchant_id_list[index:index + chunk_size]

        pipeline = [
            {"$addFields": {"txn_at": _transaction_date_expression()}},
            {
                "$match": {
                    "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
                }
            },
            {
                "$project": {
                    "period": {
                        "$cond": [
                            {"$gte": ["$txn_at", current_week_start]},
                            "this_week",
                            "last_week",
                        ]
                    },
                    "merchant_id": {
                        "$toLower": {
                            "$trim": {
                                "input": {"$toString": {"$ifNull": ["$merchant_id", ""]}}
                            }
                        }
                    },
                    "business_name": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": ["$business_name", "$merchant_id"]
                                }
                            }
                        }
                    },
                }
            },
            {
                "$match": {
                    "merchant_id": {"$in": chunk},
                }
            },
            {
                "$group": {
                    "_id": {
                        "business_name": "$business_name",
                        "period": "$period",
                    },
                    "total_count": {"$sum": 1},
                }
            },
        ]

        for row in collection.aggregate(pipeline, allowDiskUse=True):
            key = row.get("_id") or {}
            business_name = str(key.get("business_name") or "").strip()
            period = str(key.get("period") or "last_week")
            total_count = float(row.get("total_count") or 0.0)
            if not business_name:
                continue
            if business_name not in user_counts:
                user_counts[business_name] = {"last_week": 0.0, "this_week": 0.0}
            if period == "this_week":
                user_counts[business_name]["this_week"] += total_count
            else:
                user_counts[business_name]["last_week"] += total_count

    ranked_users = sorted(
        user_counts.items(),
        key=lambda item: (item[1]["this_week"], item[1]["last_week"], item[0]),
        reverse=True,
    )[:limit]

    if not ranked_users:
        return SubUserServiceVolumeSlideData(
            subtitle=subtitle,
            categories=["No Data"],
            last_week_values=[0.0],
            this_week_values=[0.0],
        )

    categories = [name for name, _ in ranked_users]
    last_week_values = [round(values["last_week"], 0) for _, values in ranked_users]
    this_week_values = [round(values["this_week"], 0) for _, values in ranked_users]

    return SubUserServiceVolumeSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_approved_breakdown(collection, settings: Settings) -> ApprovedBreakdownSlideData:
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
            settings.postgres_host,
            settings.postgres_port,
            settings.postgres_database,
            settings.postgres_username,
            settings.postgres_password,
        ]
    ):
        raise ValueError("Missing user_mgt or postgres settings in environment.")

    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")
    _, current_week_start, current_week_end = _get_week_bounds(collection)

    merchants_query = f"""
        SELECT
            SUM(
                CASE
                    WHEN LOWER(COALESCE(business_type, '')) = 'startup'
                     AND LOWER(COALESCE(kyc_status, '')) = 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_startup_approved,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(business_type, '')) = 'registered'
                     AND LOWER(COALESCE(kyc_status, '')) = 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_registered_approved,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(business_type, '')) = 'startup'
                     AND LOWER(COALESCE(kyc_status, '')) = 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_startup_approved_previous,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(business_type, '')) = 'registered'
                     AND LOWER(COALESCE(kyc_status, '')) = 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_registered_approved_previous
        FROM `{merchants_table}`
    """

    mysql_connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    try:
        with mysql_connection.cursor() as cursor:
            cursor.execute(
                merchants_query,
                (current_week_end, current_week_end, current_week_start, current_week_start),
            )
            row = cursor.fetchone() or {}
    finally:
        mysql_connection.close()

    total_startup_approved = int(row.get("total_startup_approved") or 0)
    total_registered_approved = int(row.get("total_registered_approved") or 0)

    # Single combined query — returns both current and previous unfunded counts in one round trip.
    # Uses NOT EXISTS instead of LEFT JOIN + HAVING COUNT=0, which is faster in Postgres
    # because it short-circuits on the first matching ledger row.
    unfunded_combined_query = """
        SELECT
            SUM(CASE
                WHEN w.datecreated < %(current_end)s
                 AND NOT EXISTS (
                    SELECT 1 FROM wallet_ledger wl
                    WHERE wl.wallet_id = w.id
                      AND wl.category = 'credit'
                      AND wl.amount > 0
                      AND wl.related_transaction IS NOT NULL
                      AND TRIM(wl.related_transaction::text) <> ''
                      AND wl.timestamp < %(current_end)s
                 )
                THEN 1 ELSE 0
            END) AS total_unfunded_current,
            SUM(CASE
                WHEN w.datecreated < %(prev_end)s
                 AND NOT EXISTS (
                    SELECT 1 FROM wallet_ledger wl
                    WHERE wl.wallet_id = w.id
                      AND wl.category = 'credit'
                      AND wl.amount > 0
                      AND wl.related_transaction IS NOT NULL
                      AND TRIM(wl.related_transaction::text) <> ''
                      AND wl.timestamp < %(prev_end)s
                 )
                THEN 1 ELSE 0
            END) AS total_unfunded_previous
        FROM wallet w
        WHERE w.business_id IS NOT NULL
          AND LOWER(COALESCE(w.type, '')) = 'main-user'
          AND LOWER(COALESCE(w.category, '')) = 'main'
          AND w.is_active = true
          AND w.datecreated < %(current_end)s
    """

    pg_connection = psycopg2.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_database,
        user=settings.postgres_username,
        password=settings.postgres_password,
        connect_timeout=20,
    )
    try:
        with pg_connection.cursor() as cursor:
            cursor.execute(
                unfunded_combined_query,
                {"current_end": current_week_end, "prev_end": current_week_start},
            )
            combo_row = cursor.fetchone()
            total_unfunded_merchants = int(combo_row[0]) if combo_row and combo_row[0] is not None else 0
            total_unfunded_merchants_previous = int(combo_row[1]) if combo_row and combo_row[1] is not None else 0
    finally:
        pg_connection.close()

    return ApprovedBreakdownSlideData(
        total_startup_approved=total_startup_approved,
        total_registered_approved=total_registered_approved,
        total_unfunded_merchants=total_unfunded_merchants,
        total_startup_approved_previous=int(row.get("total_startup_approved_previous") or 0),
        total_registered_approved_previous=int(row.get("total_registered_approved_previous") or 0),
        total_unfunded_merchants_previous=total_unfunded_merchants_previous,
    )


def build_funded_merchant_status(settings: Settings) -> FundedMerchantStatusSlideData:
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
            settings.postgres_host,
            settings.postgres_port,
            settings.postgres_database,
            settings.postgres_username,
            settings.postgres_password,
        ]
    ):
        raise ValueError("Missing user_mgt or postgres settings in environment.")

    funded_business_query = """
        SELECT DISTINCT w.business_id, w.user_id
        FROM wallet w
        WHERE w.business_id IS NOT NULL
          AND w.user_id IS NOT NULL
            AND LOWER(COALESCE(w.type, '')) = 'main-user'
            AND LOWER(COALESCE(w.category, '')) = 'main'
          AND w.is_active = true
          AND EXISTS (
              SELECT 1 FROM wallet_ledger wl
              WHERE wl.wallet_id = w.id
                AND LOWER(COALESCE(wl.category, '')) = 'credit'
                AND COALESCE(wl.amount, 0) > 0
                AND wl.related_transaction IS NOT NULL
                AND TRIM(wl.related_transaction::text) <> ''
          )
    """

    pg_connection = psycopg2.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_database,
        user=settings.postgres_username,
        password=settings.postgres_password,
        connect_timeout=20,
    )
    try:
        with pg_connection.cursor() as cursor:
            cursor.execute(funded_business_query)
            funded_pairs = {
                (str(row[0]).strip(), str(row[1]).strip())
                for row in cursor.fetchall()
                if row
                and row[0] is not None
                and row[1] is not None
                and str(row[0]).strip()
                and str(row[1]).strip()
            }
    finally:
        pg_connection.close()

    if not funded_pairs:
        return FundedMerchantStatusSlideData(
            total_funded_merchants=0,
            funded_active_merchants=0,
            funded_inactive_merchants=0,
        )

    funded_user_by_business: dict[str, str] = {}
    for business_id, user_id in funded_pairs:
        if business_id not in funded_user_by_business:
            funded_user_by_business[business_id] = user_id

    funded_user_ids = sorted(set(funded_user_by_business.values()))
    if not funded_user_ids:
        return FundedMerchantStatusSlideData(
            total_funded_merchants=0,
            funded_active_merchants=0,
            funded_inactive_merchants=0,
        )

    users_table = _safe_identifier(settings.user_mgt_users_table, "users")

    mysql_connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    user_is_active_by_id: dict[str, bool] = {}
    try:
        with mysql_connection.cursor() as cursor:
            chunk_size = 1000
            for i in range(0, len(funded_user_ids), chunk_size):
                chunk = funded_user_ids[i:i + chunk_size]
                placeholders = ", ".join(["%s"] * len(chunk))
                users_query = f"""
                    SELECT id, is_active
                    FROM `{users_table}`
                    WHERE id IN ({placeholders})
                """
                cursor.execute(users_query, chunk)
                for row in cursor.fetchall():
                    user_id = str(row.get("id", "")).strip()
                    if not user_id:
                        continue
                    is_active_raw = row.get("is_active", 0)
                    user_is_active_by_id[user_id] = int(is_active_raw) == 1 if is_active_raw is not None else False
    finally:
        mysql_connection.close()

    funded_active_merchants = 0
    funded_inactive_merchants = 0

    for user_id in funded_user_by_business.values():
        is_active = user_is_active_by_id.get(user_id, False)
        if is_active:
            funded_active_merchants += 1
        else:
            funded_inactive_merchants += 1

    total_funded_merchants = funded_active_merchants + funded_inactive_merchants

    return FundedMerchantStatusSlideData(
        total_funded_merchants=total_funded_merchants,
        funded_active_merchants=funded_active_merchants,
        funded_inactive_merchants=funded_inactive_merchants,
    )


def build_unapproved_breakdown(collection, settings: Settings) -> UnapprovedBreakdownSlideData:
    if not all(
        [
            settings.user_mgt_host,
            settings.user_mgt_username,
            settings.user_mgt_password,
            settings.user_mgt_dbname,
            settings.user_mgt_port,
        ]
    ):
        raise ValueError("Missing MySQL user management settings in environment.")

    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")
    _, current_week_start, current_week_end = _get_week_bounds(collection)

    query = f"""
        SELECT
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_unapproved_merchants,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND LOWER(COALESCE(business_type, '')) = 'startup'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_unapproved_startup,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND LOWER(COALESCE(business_type, '')) = 'registered'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_unapproved_registered,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND COALESCE(kyc_upgrade_requested, 0) = 0
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS kyc_not_started,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND COALESCE(kyc_upgrade_requested, 0) = 1
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS kyc_in_progress,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_unapproved_merchants_previous,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND LOWER(COALESCE(business_type, '')) = 'startup'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_unapproved_startup_previous,
            SUM(
                CASE
                    WHEN LOWER(COALESCE(kyc_status, '')) <> 'approved'
                     AND LOWER(COALESCE(business_type, '')) = 'registered'
                     AND created_at < %s
                    THEN 1 ELSE 0
                END
            ) AS total_unapproved_registered_previous
        FROM `{merchants_table}`
    """

    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=DictCursor,
        connect_timeout=20,
        read_timeout=20,
        write_timeout=20,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (
                    current_week_end,    # total_unapproved_merchants (current)
                    current_week_end,    # total_unapproved_startup (current)
                    current_week_end,    # total_unapproved_registered (current)
                    current_week_end,    # kyc_not_started (current)
                    current_week_end,    # kyc_in_progress (current)
                    current_week_start,  # total_unapproved_merchants_previous
                    current_week_start,  # total_unapproved_startup_previous
                    current_week_start,  # total_unapproved_registered_previous
                ),
            )
            row = cursor.fetchone() or {}
    finally:
        connection.close()

    return UnapprovedBreakdownSlideData(
        total_unapproved_merchants=int(row.get("total_unapproved_merchants") or 0),
        total_unapproved_startup=int(row.get("total_unapproved_startup") or 0),
        total_unapproved_registered=int(row.get("total_unapproved_registered") or 0),
        kyc_not_started=int(row.get("kyc_not_started") or 0),
        kyc_in_progress=int(row.get("kyc_in_progress") or 0),
        total_unapproved_merchants_previous=int(row.get("total_unapproved_merchants_previous") or 0),
        total_unapproved_startup_previous=int(row.get("total_unapproved_startup_previous") or 0),
        total_unapproved_registered_previous=int(row.get("total_unapproved_registered_previous") or 0),
    )


def _iter_signup_source_rows(
    settings: Settings,
    merchants_table: str,
    users_table: str,
    merchant_created_from=None,
    merchant_created_to=None,
):
    """
    Stream (signup_source, kyc_status) tuples — one row per unique merchant — from MySQL.

    Join path:
        merchant_users (user_category = 'main-user')
        -> merchants   (merchant_users.merchant_id = merchants.id)  -> kyc_status
        -> users       (merchant_users.legacy_merchant_id = users.legacy_user_id) -> device_type

    Uses SSDictCursor so the full result set is never loaded into Python memory at once,
    which keeps the inception (all-time) query safe on large tables.
    """
    date_filter = ""
    params: list[object] = []
    if merchant_created_from is not None and merchant_created_to is not None:
        date_filter = "AND m.created_at >= %s AND m.created_at < %s"
        params = [merchant_created_from, merchant_created_to]

    sql = f"""
        SELECT
            CAST(mu.merchant_id AS CHAR)                          AS merchant_id,
            LOWER(COALESCE(ANY_VALUE(m.kyc_status),  ''))         AS kyc_status,
            LOWER(TRIM(COALESCE(ANY_VALUE(u.device_type), '')))   AS signup_source
        FROM merchant_users mu
        INNER JOIN `{merchants_table}` m
            ON m.id = mu.merchant_id
            {date_filter}
        LEFT JOIN `{users_table}` u
            ON u.legacy_user_id = mu.legacy_merchant_id
        WHERE LOWER(COALESCE(mu.user_category, '')) = 'main-user'
        GROUP BY mu.merchant_id
    """

    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=SSDictCursor,
        connect_timeout=20,
        read_timeout=120,
        write_timeout=60,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            for row in cursor:
                yield str(row.get("signup_source") or ""), str(row.get("kyc_status") or "")
    finally:
        connection.close()


# Cache key depends only on MySQL settings (no Postgres needed any more).
_SIGNUP_SOURCE_MYSQL_CACHE: dict[tuple[str, ...], dict[str, dict[str, int]]] = {}


def _signup_source_mysql_cache_key(settings: Settings) -> tuple[str, ...]:
    return (
        str(settings.user_mgt_host or ""),
        str(settings.user_mgt_port or ""),
        str(settings.user_mgt_dbname or ""),
        str(settings.user_mgt_username or ""),
        str(settings.user_mgt_users_table or "users"),
        str(settings.user_mgt_merchants_table or "merchants"),
    )


def _aggregate_signup_source_counts(
    rows,
) -> dict[str, dict[str, int]]:
    approved_statuses = {"approved", "1", "true"}
    unapproved_statuses = {"pending", "0", "unapproved", "rejected", "false"}
    source_counts: dict[str, dict[str, int]] = {}
    for raw_source, status in rows:
        normalized = _normalize_signup_source(raw_source)
        if not normalized:
            continue
        if normalized not in source_counts:
            source_counts[normalized] = {"approved": 0, "unapproved": 0}
        if status in approved_statuses:
            source_counts[normalized]["approved"] += 1
        elif status in unapproved_statuses:
            source_counts[normalized]["unapproved"] += 1
    return source_counts


def _source_counts_to_slide_data(
    source_counts: dict[str, dict[str, int]],
    subtitle: str,
) -> "SignupSourceSplitSlideData":
    categories: list[str] = []
    approved_percentages: list[float] = []
    unapproved_percentages: list[float] = []
    for source, counts in sorted(
        source_counts.items(),
        key=lambda item: (item[1]["approved"] + item[1]["unapproved"], item[0]),
        reverse=True,
    ):
        total = counts["approved"] + counts["unapproved"]
        if total <= 0:
            continue
        approved_pct = round((counts["approved"] / total) * 100, 1)
        categories.append(source)
        approved_percentages.append(approved_pct)
        unapproved_percentages.append(round(100.0 - approved_pct, 1))
    return SignupSourceSplitSlideData(
        subtitle=subtitle,
        categories=categories,
        approved_percentages=approved_percentages,
        unapproved_percentages=unapproved_percentages,
    )


def build_signup_source_split(
    settings: Settings,
    merchant_created_from=None,
    merchant_created_to=None,
    user_created_from=None,
    user_created_to=None,
) -> SignupSourceSplitSlideData:
    """Inception signup-source split.

    Joins: merchant_users (main-user) -> merchants (kyc_status)
                                      -> users via legacy_merchant_id (device_type).
    The all-time result is cached in-process so subsequent calls (e.g. date-filtered
    variants) skip the large table scan.
    """
    subtitle = "Signup source mix from inception"
    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")
    users_table = _safe_identifier(settings.user_mgt_users_table, "users")

    # Only cache the unrestricted (inception) query; date-filtered calls bypass cache.
    use_cache = merchant_created_from is None and merchant_created_to is None
    cache_key = _signup_source_mysql_cache_key(settings)
    if use_cache:
        cached = _SIGNUP_SOURCE_MYSQL_CACHE.get(cache_key)
        if cached is not None:
            return _source_counts_to_slide_data(cached, subtitle)

    rows = _iter_signup_source_rows(
        settings,
        merchants_table,
        users_table,
        merchant_created_from=merchant_created_from,
        merchant_created_to=merchant_created_to,
    )
    source_counts = _aggregate_signup_source_counts(rows)

    if use_cache:
        _SIGNUP_SOURCE_MYSQL_CACHE[cache_key] = source_counts

    if not source_counts:
        return _empty_signup_source_split_data(subtitle)

    return _source_counts_to_slide_data(source_counts, subtitle)


def build_signup_source_split_new_merchants_this_week(
    collection,
    settings: Settings,
) -> SignupSourceSplitSlideData:
    """This-week-only signup-source split.

    Filters to merchants created in the current week window, then resolves device_type
    via the same join path as the inception slide:
        merchant_users (main-user) -> merchants (kyc_status, created_at filter)
                                   -> users via legacy_merchant_id (device_type).
    """
    _, current_week_start, current_week_end = _get_week_bounds(collection)
    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")
    users_table = _safe_identifier(settings.user_mgt_users_table, "users")

    rows = _iter_signup_source_rows(
        settings,
        merchants_table,
        users_table,
        merchant_created_from=current_week_start,
        merchant_created_to=current_week_end,
    )
    source_counts = _aggregate_signup_source_counts(rows)

    subtitle = (
        "Source of sign up for new merchants this week "
        f"({current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y})"
    )
    if not source_counts:
        return _empty_signup_source_split_data(subtitle)

    return _source_counts_to_slide_data(source_counts, subtitle)


def _iter_user_signup_source_rows(
    settings: Settings,
    merchants_table: str,
    users_table: str,
    user_created_from=None,
    user_created_to=None,
):
    """
    Stream (signup_source, kyc_status) tuples for sub-users created in a time window.

    Join path:
        merchant_users (user_category = 'sub-user')
        -> merchants   (merchant_users.merchant_id = merchants.id)  -> kyc_status
        -> users       (merchant_users.legacy_merchant_id = users.legacy_user_id) -> device_type

    Uses SSDictCursor for streaming; groups by user_id to avoid duplicate rows from
    multiple merchant associations per user.
    """
    date_filter = ""
    params: list[object] = []
    if user_created_from is not None and user_created_to is not None:
        date_filter = "AND mu.created_at >= %s AND mu.created_at < %s"
        params = [user_created_from, user_created_to]

    sql = f"""
        SELECT
            CAST(mu.user_id AS CHAR)                             AS user_id,
            LOWER(COALESCE(ANY_VALUE(m.kyc_status),  ''))        AS kyc_status,
            LOWER(TRIM(COALESCE(ANY_VALUE(u.device_type), '')))  AS signup_source
        FROM merchant_users mu
        INNER JOIN `{merchants_table}` m
            ON m.id = mu.merchant_id
        LEFT JOIN `{users_table}` u
            ON u.legacy_user_id = mu.legacy_merchant_id
        WHERE LOWER(COALESCE(mu.user_category, '')) = 'sub-user'
            {date_filter}
        GROUP BY mu.user_id
    """

    connection = pymysql.connect(
        host=settings.user_mgt_host,
        user=settings.user_mgt_username,
        password=settings.user_mgt_password,
        database=settings.user_mgt_dbname,
        port=settings.user_mgt_port,
        cursorclass=SSDictCursor,
        connect_timeout=20,
        read_timeout=120,
        write_timeout=60,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            for row in cursor:
                yield str(row.get("signup_source") or ""), str(row.get("kyc_status") or "")
    finally:
        connection.close()


def build_user_signup_source_split_this_week(
    collection,
    settings: Settings,
) -> SignupSourceSplitSlideData:
    """This-week-only signup-source split for sub-users.

    Filters to sub-users created in the current week window, then resolves device_type
    and kyc_status via the join path:
        merchant_users (sub-user) -> merchants (kyc_status)
                                  -> users via legacy_merchant_id (device_type).
    """
    _, current_week_start, current_week_end = _get_week_bounds(collection)
    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")
    users_table = _safe_identifier(settings.user_mgt_users_table, "users")

    rows = _iter_user_signup_source_rows(
        settings,
        merchants_table,
        users_table,
        user_created_from=current_week_start,
        user_created_to=current_week_end,
    )
    source_counts = _aggregate_signup_source_counts(rows)

    subtitle = (
        "Source of sign up for new sub-users this week "
        f"({current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y})"
    )
    if not source_counts:
        return _empty_signup_source_split_data(subtitle)

    return _source_counts_to_slide_data(source_counts, subtitle)


# ---------------------------------------------------------------------------
# Migrated Merchants Daily Trend
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MigratedMerchantsSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class OutstandingKycCsvSlideData:
    subtitle: str
    headers: list[str]
    rows: list[list[str | int]]
    last_week_csv: str
    this_week_csv: str


@dataclass(frozen=True)
class MigratedMerchantsCsvSlideData:
    subtitle: str
    last_week_total: int
    this_week_total: int
    last_week_csv: str
    this_week_csv: str


def build_migrated_merchants_trend(
    collection,
    settings: "Settings",
) -> MigratedMerchantsSlideData:
    """Daily count of migrated main-users this week vs last week (Mon–Sun)."""
    if not all([
        settings.user_mgt_host,
        settings.user_mgt_username,
        settings.user_mgt_password,
        settings.user_mgt_dbname,
        settings.user_mgt_port,
    ]):
        days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        return MigratedMerchantsSlideData(
            subtitle="Migrated merchants this week vs last week",
            categories=days,
            last_week_values=[0] * 7,
            this_week_values=[0] * 7,
        )

    configured_users_table = _safe_identifier(settings.user_mgt_users_table, "users")
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    # Prefer configured table first, then fallback to common alternatives.
    users_table_candidates: list[str] = []
    for candidate in [configured_users_table, "users", "user_mgt_users"]:
        safe_candidate = _safe_identifier(candidate, "users")
        if safe_candidate not in users_table_candidates:
            users_table_candidates.append(safe_candidate)

    # MySQL DAYOFWEEK: 1=Sun, 2=Mon, 3=Tue, 4=Wed, 5=Thu, 6=Fri, 7=Sat
    last_week_counts = {i: 0 for i in range(1, 8)}
    this_week_counts = {i: 0 for i in range(1, 8)}

    rows = []
    retryable_errors = (AttributeError, pymysql.err.OperationalError, pymysql.err.InterfaceError)
    query_succeeded = False
    last_table_error = None
    for users_table in users_table_candidates:
        query = f"""
            SELECT
                DAYOFWEEK(created_at) AS day_of_week,
                CASE
                    WHEN created_at >= %s THEN 'this_week'
                    ELSE 'last_week'
                END AS period,
                COUNT(*) AS total
            FROM `{users_table}`
            WHERE is_migrated_user = 1
              AND migrated_user_category = 'main-user'
              AND created_at >= %s
              AND created_at < %s
            GROUP BY DAYOFWEEK(created_at), period
            ORDER BY DAYOFWEEK(created_at)
        """

        for attempt in range(2):
            connection = pymysql.connect(
                host=settings.user_mgt_host,
                user=settings.user_mgt_username,
                password=settings.user_mgt_password,
                database=settings.user_mgt_dbname,
                port=settings.user_mgt_port,
                cursorclass=DictCursor,
                connect_timeout=20,
                read_timeout=30,
                write_timeout=30,
            )
            try:
                connection.ping(reconnect=True)
                with connection.cursor() as cursor:
                    cursor.execute(
                        query,
                        (current_week_start, previous_week_start, current_week_end),
                    )
                    rows = cursor.fetchall()
                query_succeeded = True
                break
            except pymysql.err.ProgrammingError as exc:
                # 1146 = table does not exist, try next candidate table.
                if exc.args and int(exc.args[0]) == 1146:
                    last_table_error = exc
                    break
                raise
            except retryable_errors:
                if attempt == 1:
                    raise
            finally:
                connection.close()

        if query_succeeded:
            break

    if not query_succeeded and last_table_error is not None:
        raise last_table_error

    for row in rows:
        dow = int(row.get("day_of_week", 0))
        period = str(row.get("period", "last_week"))
        total = int(row.get("total", 0))
        if 1 <= dow <= 7:
            if period == "this_week":
                this_week_counts[dow] = total
            else:
                last_week_counts[dow] = total

    # Re-order Mon(2)…Sat(7), Sun(1) so x-axis reads Mon–Sun
    mon_to_sun_dow = [2, 3, 4, 5, 6, 7, 1]
    day_labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    last_week_values = [last_week_counts[d] for d in mon_to_sun_dow]
    this_week_values = [this_week_counts[d] for d in mon_to_sun_dow]

    subtitle = (
        "Migrated merchants (main-user) by day | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return MigratedMerchantsSlideData(
        subtitle=subtitle,
        categories=day_labels,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_outstanding_kyc_csv_exports(
    collection,
    settings: "Settings",
) -> OutstandingKycCsvSlideData:
    """Export pending-KYC merchants for last week and this week and return slide-ready summary data."""
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    subtitle = (
        "Pending KYC merchants exported to CSV | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    output_dir = settings.output_file.parent
    last_week_path = output_dir / "outstanding_kyc_last_week.csv"
    this_week_path = output_dir / "outstanding_kyc_this_week.csv"

    headers = ["id", "merchant_code", "business_type", "kyc_status", "created_at", "updated_at"]

    if not all([
        settings.user_mgt_host,
        settings.user_mgt_username,
        settings.user_mgt_password,
        settings.user_mgt_dbname,
        settings.user_mgt_port,
    ]):
        for path in (last_week_path, this_week_path):
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(headers)
        return OutstandingKycCsvSlideData(
            subtitle=subtitle,
            headers=["Period", "Pending KYC Merchants", "CSV File"],
            rows=[
                ["Last Week", 0, last_week_path.name],
                ["This Week", 0, this_week_path.name],
            ],
            last_week_csv=str(last_week_path),
            this_week_csv=str(this_week_path),
        )

    merchants_table = _safe_identifier(settings.user_mgt_merchants_table, "merchants")

    query = f"""
        SELECT
            CAST(id AS CHAR) AS id,
            COALESCE(merchant_code, '') AS merchant_code,
            COALESCE(business_type, '') AS business_type,
            LOWER(COALESCE(kyc_status, '')) AS kyc_status,
            created_at,
            updated_at,
            CASE
                WHEN created_at >= %s THEN 'this_week'
                ELSE 'last_week'
            END AS period
        FROM `{merchants_table}`
        WHERE LOWER(COALESCE(kyc_status, '')) = 'pending'
          AND created_at >= %s
          AND created_at < %s
        ORDER BY created_at DESC
    """

    retryable_errors = (AttributeError, pymysql.err.OperationalError, pymysql.err.InterfaceError)
    rows: list[dict] = []
    for attempt in range(2):
        connection = pymysql.connect(
            host=settings.user_mgt_host,
            user=settings.user_mgt_username,
            password=settings.user_mgt_password,
            database=settings.user_mgt_dbname,
            port=settings.user_mgt_port,
            cursorclass=DictCursor,
            connect_timeout=20,
            read_timeout=30,
            write_timeout=30,
        )
        try:
            connection.ping(reconnect=True)
            with connection.cursor() as cursor:
                cursor.execute(
                    query,
                    (current_week_start, previous_week_start, current_week_end),
                )
                rows = cursor.fetchall() or []
            break
        except retryable_errors:
            if attempt == 1:
                raise
        finally:
            connection.close()

    last_week_rows: list[list[str]] = []
    this_week_rows: list[list[str]] = []

    def _to_text(value) -> str:
        if value is None:
            return ""
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S")
        return str(value)

    for row in rows:
        export_row = [
            _to_text(row.get("id")),
            _to_text(row.get("merchant_code")),
            _to_text(row.get("business_type")),
            _to_text(row.get("kyc_status")),
            _to_text(row.get("created_at")),
            _to_text(row.get("updated_at")),
        ]
        if str(row.get("period") or "last_week") == "this_week":
            this_week_rows.append(export_row)
        else:
            last_week_rows.append(export_row)

    for path, payload in ((last_week_path, last_week_rows), (this_week_path, this_week_rows)):
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            writer.writerows(payload)

    return OutstandingKycCsvSlideData(
        subtitle=subtitle,
        headers=["Period", "Pending KYC Merchants", "CSV File"],
        rows=[
            ["Last Week", len(last_week_rows), last_week_path.name],
            ["This Week", len(this_week_rows), this_week_path.name],
        ],
        last_week_csv=str(last_week_path),
        this_week_csv=str(this_week_path),
    )


def build_migrated_merchants_csv_exports(
    collection,
    settings: "Settings",
) -> MigratedMerchantsCsvSlideData:
    """Export migrated main-users for last week and this week and return KPI-ready counts."""
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    subtitle = (
        "Migrated main-user merchants exported to CSV | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    output_dir = settings.output_file.parent
    last_week_path = output_dir / "migrated_merchants_last_week.csv"
    this_week_path = output_dir / "migrated_merchants_this_week.csv"

    headers = [
        "id",
        "first_name",
        "last_name",
        "email",
        "phone_number",
        "username",
        "legacy_user_id",
        "migration_completed",
        "migrated_user_category",
        "migrated_at",
        "created_at",
        "updated_at",
    ]

    if not all([
        settings.user_mgt_host,
        settings.user_mgt_username,
        settings.user_mgt_password,
        settings.user_mgt_dbname,
        settings.user_mgt_port,
    ]):
        for path in (last_week_path, this_week_path):
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(headers)
        return MigratedMerchantsCsvSlideData(
            subtitle=subtitle,
            last_week_total=0,
            this_week_total=0,
            last_week_csv=str(last_week_path),
            this_week_csv=str(this_week_path),
        )

    users_table = _safe_identifier(settings.user_mgt_users_table, "users")

    query = f"""
        SELECT
            CAST(id AS CHAR) AS id,
            COALESCE(first_name, '') AS first_name,
            COALESCE(last_name, '') AS last_name,
            COALESCE(email, '') AS email,
            COALESCE(phone_number, '') AS phone_number,
            COALESCE(username, '') AS username,
            COALESCE(CAST(legacy_user_id AS CHAR), '') AS legacy_user_id,
            migration_completed,
            COALESCE(migrated_user_category, '') AS migrated_user_category,
            COALESCE(updated_at, created_at) AS migrated_at,
            created_at,
            updated_at,
            CASE
                WHEN COALESCE(updated_at, created_at) >= %s THEN 'this_week'
                ELSE 'last_week'
            END AS period
        FROM `{users_table}`
        WHERE migration_completed = 1
          AND migrated_user_category = 'main-user'
          AND COALESCE(updated_at, created_at) >= %s
          AND COALESCE(updated_at, created_at) < %s
        ORDER BY COALESCE(updated_at, created_at) DESC
    """

    retryable_errors = (AttributeError, pymysql.err.OperationalError, pymysql.err.InterfaceError)
    rows: list[dict] = []
    for attempt in range(2):
        connection = pymysql.connect(
            host=settings.user_mgt_host,
            user=settings.user_mgt_username,
            password=settings.user_mgt_password,
            database=settings.user_mgt_dbname,
            port=settings.user_mgt_port,
            cursorclass=DictCursor,
            connect_timeout=20,
            read_timeout=30,
            write_timeout=30,
        )
        try:
            connection.ping(reconnect=True)
            with connection.cursor() as cursor:
                cursor.execute(
                    query,
                    (current_week_start, previous_week_start, current_week_end),
                )
                rows = cursor.fetchall() or []
            break
        except retryable_errors:
            if attempt == 1:
                raise
        finally:
            connection.close()

    last_week_rows: list[list[str]] = []
    this_week_rows: list[list[str]] = []

    def _to_text(value) -> str:
        if value is None:
            return ""
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S")
        return str(value)

    for row in rows:
        export_row = [
            _to_text(row.get("id")),
            _to_text(row.get("first_name")),
            _to_text(row.get("last_name")),
            _to_text(row.get("email")),
            _to_text(row.get("phone_number")),
            _to_text(row.get("username")),
            _to_text(row.get("legacy_user_id")),
            _to_text(row.get("migration_completed")),
            _to_text(row.get("migrated_user_category")),
            _to_text(row.get("migrated_at")),
            _to_text(row.get("created_at")),
            _to_text(row.get("updated_at")),
        ]
        if str(row.get("period") or "last_week") == "this_week":
            this_week_rows.append(export_row)
        else:
            last_week_rows.append(export_row)

    for path, payload in ((last_week_path, last_week_rows), (this_week_path, this_week_rows)):
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            writer.writerows(payload)

    return MigratedMerchantsCsvSlideData(
        subtitle=subtitle,
        last_week_total=len(last_week_rows),
        this_week_total=len(this_week_rows),
        last_week_csv=str(last_week_path),
        this_week_csv=str(this_week_path),
    )
