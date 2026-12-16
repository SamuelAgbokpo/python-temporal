from dataclasses import dataclass
from datetime import datetime, timedelta

from pymongo.collection import Collection


@dataclass(frozen=True)
class PlatformKpiSlideData:
    subtitle: str
    metrics: dict[str, str]


@dataclass(frozen=True)
class WeeklyGrowthSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


@dataclass(frozen=True)
class ProductMixSlideData:
    subtitle: str
    categories: list[str]
    values: list[int]


@dataclass(frozen=True)
class PaymentChannelGrowthSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class PlatformChannelGrowthSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class SalesCountByChannelProjectionSlideData:
    subtitle: str
    categories: list[str]
    series: list[dict[str, list[int]]]


@dataclass(frozen=True)
class DailySalesCountSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class TransactionSuccessRateByChannelSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


@dataclass(frozen=True)
class ChannelByUtilSlideData:
    subtitle: str
    categories: list[str]
    series: list[dict[str, list[int]]]


@dataclass(frozen=True)
class ChannelAnalyticsHighlightsSlideData:
    subtitle: str
    most_used_channel_from_last_week: str
    channels_with_uptrend: str
    channel_with_downtrend: str


@dataclass(frozen=True)
class ChannelInsightsSlideData:
    subtitle: str
    users_new_channel: str
    top_channel_growth: str
    current_most_used_channel: str


@dataclass(frozen=True)
class UserDynamicsSlideData:
    subtitle: str
    user_growth_last_vs_this_week: str
    returning_users: str
    churn_rate: str


@dataclass(frozen=True)
class TotalUsersTrendSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class UserUsageByUtilSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class UtilityDistributionSlideData:
    subtitle: str
    categories: list[str]
    values: list[int]


@dataclass(frozen=True)
class CustomerBehaviourSlideData:
    subtitle: str
    metrics: dict[str, str]


@dataclass(frozen=True)
class MerchantPerformanceSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


@dataclass(frozen=True)
class ServiceSuccessRateMonthlySlideData:
    subtitle: str
    categories: list[str]
    series: list[dict[str, list[float]]]


@dataclass(frozen=True)
class MerchantActivitySlideData:
    subtitle: str
    metrics: dict[str, str]


@dataclass(frozen=True)
class TransferOperationalKpiSlideData:
    subtitle: str
    metrics: dict[str, str]


@dataclass(frozen=True)
class CoreWeekStats:
    previous_week_start: datetime
    current_week_start: datetime
    current_week_end: datetime
    current_transactions: float
    previous_transactions: float
    current_tpv: float
    previous_tpv: float
    current_users: set[str]
    previous_users: set[str]
    current_merchants: set[str]
    previous_merchants: set[str]
    current_success_rate: float
    previous_success_rate: float


def _format_count(value: float) -> str:
    return f"{int(round(value)):,}"


def _format_currency(value: float) -> str:
    if value >= 1_000_000:
        return f"₦{value / 1_000_000:.2f}M"
    if value >= 1_000:
        return f"₦{value / 1_000:.1f}K"
    return f"₦{value:,.0f}"


def _format_number(value: float, decimals: int = 2) -> str:
    return f"{value:.{decimals}f}"


def _format_rate(value: float) -> str:
    return f"{value:.1f}%"


def _wow(current: float, previous: float) -> float:
    if previous == 0:
        return 0.0
    return ((current - previous) / previous) * 100


def _percentage_change_text(current: float, previous: float) -> str:
    return f"{_wow(current, previous):+.1f}%"


def _non_empty_set(values: list[object]) -> set[str]:
    return {
        str(item).strip()
        for item in values
        if item is not None and str(item).strip() != ""
    }


def _amount_expression() -> dict:
    return {
        "$convert": {
            "input": {"$ifNull": ["$actual_amount", "$amount"]},
            "to": "double",
            "onError": 0,
            "onNull": 0,
        }
    }


def _transaction_date_expression() -> dict:
    return {
        "$switch": {
            "branches": [
                {
                    "case": {"$eq": [{"$type": "$date_completed"}, "date"]},
                    "then": "$date_completed",
                },
                {
                    "case": {
                        "$and": [
                            {"$eq": [{"$type": "$date_completed"}, "string"]},
                            {"$gt": [{"$strLenCP": {"$trim": {"input": "$date_completed"}}}, 0]},
                        ]
                    },
                    "then": {
                        "$dateFromString": {
                            "dateString": "$date_completed",
                            "format": "%Y-%m-%d %H:%M:%S",
                            "onError": None,
                            "onNull": None,
                        }
                    },
                },
                {
                    "case": {"$eq": [{"$type": "$createdAt"}, "date"]},
                    "then": "$createdAt",
                },
                {
                    "case": {
                        "$and": [
                            {"$eq": [{"$type": "$date_created"}, "string"]},
                            {"$gt": [{"$strLenCP": {"$trim": {"input": "$date_created"}}}, 0]},
                        ]
                    },
                    "then": {
                        "$dateFromString": {
                            "dateString": "$date_created",
                            "format": "%Y-%m-%d %H:%M:%S",
                            "onError": None,
                            "onNull": None,
                        }
                    },
                },
            ],
            "default": None,
        }
    }


def _user_key_expression() -> dict:
    return {
        "$trim": {
            "input": {
                "$toString": {
                    "$ifNull": [
                        "$user_id",
                        {"$ifNull": ["$receiver", "$email"]},
                    ]
                }
            }
        }
    }


def _merchant_key_expression() -> dict:
    return {
        "$trim": {
            "input": {
                "$toString": {
                    "$ifNull": [
                        "$business_name",
                        {
                            "$ifNull": [
                                "$merchant_id",
                                {
                                    "$ifNull": [
                                        "$merchant_code",
                                        {"$ifNull": ["$adept_account_number", "$terminal_id"]},
                                    ]
                                },
                            ]
                        },
                    ]
                }
            }
        }
    }


def _success_condition() -> dict:
    return {
        "$in": [
            {"$toLower": {"$ifNull": ["$status", ""]}},
            ["fulfilled", "successful", "success", "completed"],
        ]
    }


def _get_week_bounds(collection: Collection) -> tuple[datetime, datetime, datetime]:
    date_expr = _transaction_date_expression()

    latest_rows = list(
        collection.aggregate(
            [
                {"$addFields": {"txn_at": date_expr}},
                {"$match": {"txn_at": {"$ne": None}}},
                {"$sort": {"txn_at": -1}},
                {"$limit": 1},
                {"$project": {"txn_at": 1}},
            ]
        )
    )

    if not latest_rows:
        raise ValueError("No records with a valid transaction date were found.")

    latest_txn_at: datetime = latest_rows[0]["txn_at"]
    current_week_start = (
        latest_txn_at - timedelta(days=latest_txn_at.weekday())
    ).replace(hour=0, minute=0, second=0, microsecond=0)
    current_week_end = current_week_start + timedelta(days=7)
    previous_week_start = current_week_start - timedelta(days=7)

    return previous_week_start, current_week_start, current_week_end


def _build_core_week_stats(collection: Collection) -> CoreWeekStats:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": previous_week_start, "$lt": current_week_end},
            }
        },
        {
            "$group": {
                "_id": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        "current",
                        "previous",
                    ]
                },
                "transactions": {"$sum": 1},
                "successful": {"$sum": {"$cond": [_success_condition(), 1, 0]}},
                "tpv": {"$sum": _amount_expression()},
                "users": {"$addToSet": _user_key_expression()},
                "merchants": {"$addToSet": _merchant_key_expression()},
            }
        },
    ]

    grouped = {row["_id"]: row for row in collection.aggregate(pipeline)}

    current = grouped.get("current", {})
    previous = grouped.get("previous", {})

    current_transactions = float(current.get("transactions", 0))
    previous_transactions = float(previous.get("transactions", 0))

    current_tpv = float(current.get("tpv", 0.0))
    previous_tpv = float(previous.get("tpv", 0.0))

    current_users = _non_empty_set(current.get("users", []))
    previous_users = _non_empty_set(previous.get("users", []))

    current_merchants = _non_empty_set(current.get("merchants", []))
    previous_merchants = _non_empty_set(previous.get("merchants", []))

    current_success = float(current.get("successful", 0.0))
    previous_success = float(previous.get("successful", 0.0))

    current_success_rate = (
        (current_success / current_transactions * 100) if current_transactions else 0.0
    )
    previous_success_rate = (
        (previous_success / previous_transactions * 100) if previous_transactions else 0.0
    )

    return CoreWeekStats(
        previous_week_start=previous_week_start,
        current_week_start=current_week_start,
        current_week_end=current_week_end,
        current_transactions=current_transactions,
        previous_transactions=previous_transactions,
        current_tpv=current_tpv,
        previous_tpv=previous_tpv,
        current_users=current_users,
        previous_users=previous_users,
        current_merchants=current_merchants,
        previous_merchants=previous_merchants,
        current_success_rate=current_success_rate,
        previous_success_rate=previous_success_rate,
    )


def build_platform_kpi_snapshot(collection: Collection) -> PlatformKpiSlideData:
    stats = _build_core_week_stats(collection)

    current_users = float(len(stats.current_users))
    previous_users = float(len(stats.previous_users))
    current_merchants = float(len(stats.current_merchants))
    previous_merchants = float(len(stats.previous_merchants))

    current_atv = (
        stats.current_tpv / stats.current_transactions if stats.current_transactions else 0.0
    )
    previous_atv = (
        stats.previous_tpv / stats.previous_transactions if stats.previous_transactions else 0.0
    )

    metrics = {
        "Total Transactions": (
            f"{_format_count(stats.current_transactions)} "
            f"{_percentage_change_text(stats.current_transactions, stats.previous_transactions)}"
        ),
        "Total Payment Volume": (
            f"{_format_currency(stats.current_tpv)} "
            f"{_percentage_change_text(stats.current_tpv, stats.previous_tpv)}"
        ),
        "Average Transaction Value": (
            f"{_format_currency(current_atv)} "
            f"{_percentage_change_text(current_atv, previous_atv)}"
        ),
        "Unique Users": (
            f"{_format_count(current_users)} "
            f"{_percentage_change_text(current_users, previous_users)}"
        ),
        "Active Merchants": (
            f"{_format_count(current_merchants)} "
            f"{_percentage_change_text(current_merchants, previous_merchants)}"
        ),
        "Success Rate": (
            f"{_format_rate(stats.current_success_rate)} "
            f"{_percentage_change_text(stats.current_success_rate, stats.previous_success_rate)}"
        ),
    }

    subtitle = (
        "Platform KPI snapshot | "
        f"{stats.current_week_start:%d %b %Y} to {(stats.current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )
    return PlatformKpiSlideData(subtitle=subtitle, metrics=metrics)


def build_weekly_growth(collection: Collection) -> WeeklyGrowthSlideData:
    stats = _build_core_week_stats(collection)

    subtitle = (
        "Weekly growth metrics | "
        f"{stats.current_week_start:%d %b %Y} to {(stats.current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return WeeklyGrowthSlideData(
        subtitle=subtitle,
        categories=["Transactions", "TPV", "Users", "Merchants"],
        last_week_values=[
            stats.previous_transactions,
            stats.previous_tpv,
            float(len(stats.previous_users)),
            float(len(stats.previous_merchants)),
        ],
        this_week_values=[
            stats.current_transactions,
            stats.current_tpv,
            float(len(stats.current_users)),
            float(len(stats.current_merchants)),
        ],
    )


def build_product_mix(collection: Collection) -> ProductMixSlideData:
    _, current_week_start, current_week_end = _get_week_bounds(collection)

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": current_week_start, "$lt": current_week_end},
            }
        },
        {
            "$project": {
                "service": {
                    "$toUpper": {
                        "$trim": {"input": {"$ifNull": ["$service", "UNKNOWN"]}}
                    }
                }
            }
        },
        {"$group": {"_id": "$service", "count": {"$sum": 1}}},
        {"$match": {"_id": {"$ne": ""}}},
        {"$sort": {"count": -1, "_id": 1}},
    ]

    rows = list(collection.aggregate(pipeline))
    categories = [str(row.get("_id", "UNKNOWN")) for row in rows]
    values = [int(row.get("count", 0)) for row in rows]

    if not categories:
        categories = ["NO DATA"]
        values = [1]

    subtitle = (
        "Transactions by service | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y}"
    )
    return ProductMixSlideData(subtitle=subtitle, categories=categories, values=values)


def build_service_volume_growth(collection: Collection) -> MerchantPerformanceSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "service": {
                    "$toUpper": {
                        "$trim": {"input": {"$ifNull": ["$service", "UNKNOWN"]}}
                    }
                },
                "amount": _amount_expression(),
            }
        },
        {"$match": {"service": {"$nin": ["", "UNKNOWN"]}}},
        {
            "$group": {
                "_id": {"period": "$period", "service": "$service"},
                "tpv": {"$sum": "$amount"},
            }
        },
    ]

    service_map: dict[str, dict[str, float]] = {}
    for row in collection.aggregate(pipeline):
        service = str(row.get("_id", {}).get("service", "UNKNOWN"))
        period = str(row.get("_id", {}).get("period", "last_week"))
        tpv = float(row.get("tpv", 0.0))
        if service not in service_map:
            service_map[service] = {"last_week": 0.0, "this_week": 0.0}
        service_map[service][period] = tpv

    categories = sorted(
        service_map.keys(),
        key=lambda key: service_map[key]["this_week"],
        reverse=True,
    )

    if not categories:
        categories = ["NO DATA"]
        last_week_values = [0.0]
        this_week_values = [0.0]
    else:
        last_week_values = [service_map[item]["last_week"] for item in categories]
        this_week_values = [service_map[item]["this_week"] for item in categories]

    subtitle = (
        "Total volume by service | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return MerchantPerformanceSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_service_transaction_count_growth(collection: Collection) -> MerchantPerformanceSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "service": {
                    "$toUpper": {
                        "$trim": {"input": {"$ifNull": ["$service", "UNKNOWN"]}}
                    }
                },
            }
        },
        {"$match": {"service": {"$nin": ["", "UNKNOWN"]}}},
        {
            "$group": {
                "_id": {"period": "$period", "service": "$service"},
                "count": {"$sum": 1},
            }
        },
    ]

    service_map: dict[str, dict[str, float]] = {}
    for row in collection.aggregate(pipeline):
        service = str(row.get("_id", {}).get("service", "UNKNOWN"))
        period = str(row.get("_id", {}).get("period", "last_week"))
        count = float(row.get("count", 0))
        if service not in service_map:
            service_map[service] = {"last_week": 0.0, "this_week": 0.0}
        service_map[service][period] = count

    categories = sorted(
        service_map.keys(),
        key=lambda key: service_map[key]["this_week"],
        reverse=True,
    )

    if not categories:
        categories = ["NO DATA"]
        last_week_values = [0.0]
        this_week_values = [0.0]
    else:
        last_week_values = [service_map[item]["last_week"] for item in categories]
        this_week_values = [service_map[item]["this_week"] for item in categories]

    subtitle = (
        "Transaction count by service | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return MerchantPerformanceSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_sales_count_by_service(collection: Collection) -> PaymentChannelGrowthSlideData:
    """Build sales count by service comparing this week vs last week."""
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "service": {
                    "$toUpper": {
                        "$trim": {"input": {"$ifNull": ["$service", "UNKNOWN"]}}
                    }
                },
            }
        },
        {"$match": {"service": {"$nin": ["", "UNKNOWN"]}}},
        {"$group": {"_id": {"period": "$period", "service": "$service"}, "count": {"$sum": 1}}},
    ]

    service_map: dict[str, dict[str, int]] = {}
    for row in collection.aggregate(pipeline):
        service = str(row.get("_id", {}).get("service", "UNKNOWN"))
        period = str(row.get("_id", {}).get("period", "last_week"))
        count = int(row.get("count", 0))
        if service not in service_map:
            service_map[service] = {"last_week": 0, "this_week": 0}
        service_map[service][period] = count

    categories = sorted(
        service_map.keys(),
        key=lambda key: service_map[key]["this_week"],
        reverse=True,
    )

    if not categories:
        categories = ["NO DATA"]
        last_week_values = [0]
        this_week_values = [0]
    else:
        last_week_values = [service_map[item]["last_week"] for item in categories]
        this_week_values = [service_map[item]["this_week"] for item in categories]

    subtitle = (
        "Sales count by service | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return PaymentChannelGrowthSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_service_success_rate_monthly(collection: Collection) -> ServiceSuccessRateMonthlySlideData:
    """Build weekly success-rate trend by service for the current month."""
    now = datetime.now()
    month_start = datetime(now.year, now.month, 1)
    if now.month == 12:
        next_month_start = datetime(now.year + 1, 1, 1)
    else:
        next_month_start = datetime(now.year, now.month + 1, 1)

    week_labels = ["Week 1", "Week 2", "Week 3", "Week 4"]
    service_labels = ["POWER", "TV", "AIRTIME", "DATA"]

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": month_start, "$lt": next_month_start},
            }
        },
        {
            "$project": {
                "day": {"$dayOfMonth": "$txn_at"},
                "is_success": {"$cond": [_success_condition(), 1, 0]},
                "service_bucket": {
                    "$switch": {
                        "branches": [
                            {
                                "case": {
                                    "$regexMatch": {
                                        "input": {"$toLower": {"$ifNull": ["$service", ""]}},
                                        "regex": "power|electric",
                                    }
                                },
                                "then": "POWER",
                            },
                            {
                                "case": {
                                    "$regexMatch": {
                                        "input": {"$toLower": {"$ifNull": ["$service", ""]}},
                                        "regex": "tv|cable",
                                    }
                                },
                                "then": "TV",
                            },
                            {
                                "case": {
                                    "$regexMatch": {
                                        "input": {"$toLower": {"$ifNull": ["$service", ""]}},
                                        "regex": "airtime",
                                    }
                                },
                                "then": "AIRTIME",
                            },
                            {
                                "case": {
                                    "$regexMatch": {
                                        "input": {"$toLower": {"$ifNull": ["$service", ""]}},
                                        "regex": "data",
                                    }
                                },
                                "then": "DATA",
                            },
                        ],
                        "default": "OTHER",
                    }
                },
                "week_label": {
                    "$switch": {
                        "branches": [
                            {"case": {"$lte": [{"$dayOfMonth": "$txn_at"}, 7]}, "then": "Week 1"},
                            {"case": {"$lte": [{"$dayOfMonth": "$txn_at"}, 14]}, "then": "Week 2"},
                            {"case": {"$lte": [{"$dayOfMonth": "$txn_at"}, 21]}, "then": "Week 3"},
                        ],
                        "default": "Week 4",
                    }
                },
            }
        },
        {"$match": {"service_bucket": {"$in": service_labels}}},
        {
            "$group": {
                "_id": {
                    "service": "$service_bucket",
                    "week": "$week_label",
                },
                "total": {"$sum": 1},
                "success": {"$sum": "$is_success"},
            }
        },
    ]

    rate_map: dict[str, dict[str, float]] = {
        service: {week: 0.0 for week in week_labels}
        for service in service_labels
    }

    for row in collection.aggregate(pipeline):
        service = str(row.get("_id", {}).get("service", "")).upper()
        week = str(row.get("_id", {}).get("week", ""))
        total = float(row.get("total", 0))
        success = float(row.get("success", 0))
        if service not in rate_map or week not in rate_map[service]:
            continue
        rate_map[service][week] = (success / total) * 100 if total > 0 else 0.0

    series = [
        {
            "name": service.title(),
            "values": [round(rate_map[service][week], 1) for week in week_labels],
        }
        for service in service_labels
    ]

    subtitle = f"Weekly success rate by service | {month_start:%B %Y}"

    return ServiceSuccessRateMonthlySlideData(
        subtitle=subtitle,
        categories=week_labels,
        series=series,
    )


def build_service_failure_rate_monthly(collection: Collection) -> ServiceSuccessRateMonthlySlideData:
    """Build weekly failure-rate trend by service for the current month."""
    now = datetime.now()
    month_start = datetime(now.year, now.month, 1)
    if now.month == 12:
        next_month_start = datetime(now.year + 1, 1, 1)
    else:
        next_month_start = datetime(now.year, now.month + 1, 1)

    week_labels = ["Week 1", "Week 2", "Week 3", "Week 4"]
    service_labels = ["POWER", "TV", "AIRTIME", "DATA"]

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": month_start, "$lt": next_month_start},
            }
        },
        {
            "$project": {
                "is_success": {"$cond": [_success_condition(), 1, 0]},
                "service_bucket": {
                    "$switch": {
                        "branches": [
                            {
                                "case": {
                                    "$regexMatch": {
                                        "input": {"$toLower": {"$ifNull": ["$service", ""]}},
                                        "regex": "power|electric",
                                    }
                                },
                                "then": "POWER",
                            },
                            {
                                "case": {
                                    "$regexMatch": {
                                        "input": {"$toLower": {"$ifNull": ["$service", ""]}},
                                        "regex": "tv|cable",
                                    }
                                },
                                "then": "TV",
                            },
                            {
                                "case": {
                                    "$regexMatch": {
                                        "input": {"$toLower": {"$ifNull": ["$service", ""]}},
                                        "regex": "airtime",
                                    }
                                },
                                "then": "AIRTIME",
                            },
                            {
                                "case": {
                                    "$regexMatch": {
                                        "input": {"$toLower": {"$ifNull": ["$service", ""]}},
                                        "regex": "data",
                                    }
                                },
                                "then": "DATA",
                            },
                        ],
                        "default": "OTHER",
                    }
                },
                "week_label": {
                    "$switch": {
                        "branches": [
                            {"case": {"$lte": [{"$dayOfMonth": "$txn_at"}, 7]}, "then": "Week 1"},
                            {"case": {"$lte": [{"$dayOfMonth": "$txn_at"}, 14]}, "then": "Week 2"},
                            {"case": {"$lte": [{"$dayOfMonth": "$txn_at"}, 21]}, "then": "Week 3"},
                        ],
                        "default": "Week 4",
                    }
                },
            }
        },
        {"$match": {"service_bucket": {"$in": service_labels}}},
        {
            "$group": {
                "_id": {
                    "service": "$service_bucket",
                    "week": "$week_label",
                },
                "total": {"$sum": 1},
                "success": {"$sum": "$is_success"},
            }
        },
    ]

    rate_map: dict[str, dict[str, float]] = {
        service: {week: 0.0 for week in week_labels}
        for service in service_labels
    }

    for row in collection.aggregate(pipeline):
        service = str(row.get("_id", {}).get("service", "")).upper()
        week = str(row.get("_id", {}).get("week", ""))
        total = float(row.get("total", 0))
        success = float(row.get("success", 0))
        if service not in rate_map or week not in rate_map[service]:
            continue
        failure = total - success
        rate_map[service][week] = (failure / total) * 100 if total > 0 else 0.0

    series = [
        {
            "name": service.title(),
            "values": [round(rate_map[service][week], 1) for week in week_labels],
        }
        for service in service_labels
    ]

    subtitle = f"Weekly failure rate by service | {month_start:%B %Y}"

    return ServiceSuccessRateMonthlySlideData(
        subtitle=subtitle,
        categories=week_labels,
        series=series,
    )


def build_payment_channel_growth(collection: Collection) -> PaymentChannelGrowthSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "payment_method": {
                    "$toUpper": {
                        "$trim": {
                            "input": {"$ifNull": ["$payment_method", "UNKNOWN"]}
                        }
                    }
                },
            }
        },
        {
            "$match": {
                "payment_method": {"$nin": ["", "UNKNOWN"]}
            }
        },
        {"$group": {"_id": {"period": "$period", "channel": "$payment_method"}, "count": {"$sum": 1}}},
    ]

    channel_map: dict[str, dict[str, int]] = {}
    for row in collection.aggregate(pipeline):
        channel = str(row.get("_id", {}).get("channel", "UNKNOWN"))
        period = str(row.get("_id", {}).get("period", "last_week"))
        count = int(row.get("count", 0))
        if not channel.strip() or channel == "UNKNOWN":
            continue
        if channel not in channel_map:
            channel_map[channel] = {"last_week": 0, "this_week": 0}
        channel_map[channel][period] = count

    categories = sorted(
        channel_map.keys(),
        key=lambda item: channel_map[item]["this_week"],
        reverse=True,
    )

    if not categories:
        categories = ["NO DATA"]
        last_week_values = [0]
        this_week_values = [0]
    else:
        last_week_values = [channel_map[channel]["last_week"] for channel in categories]
        this_week_values = [channel_map[channel]["this_week"] for channel in categories]

    subtitle = (
        "Transactions by payment method | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return PaymentChannelGrowthSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_platform_channel_growth(collection: Collection) -> PlatformChannelGrowthSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "channel": {
                    "$toUpper": {
                        "$trim": {
                            "input": {"$ifNull": ["$platform", "UNKNOWN"]}
                        }
                    }
                },
            }
        },
        {
            "$match": {
                "channel": {"$nin": ["", "UNKNOWN"]}
            }
        },
        {"$group": {"_id": {"period": "$period", "channel": "$channel"}, "count": {"$sum": 1}}},
    ]

    channel_map: dict[str, dict[str, int]] = {}
    for row in collection.aggregate(pipeline):
        channel = str(row.get("_id", {}).get("channel", "UNKNOWN"))
        period = str(row.get("_id", {}).get("period", "last_week"))
        count = int(row.get("count", 0))
        if not channel.strip() or channel == "UNKNOWN":
            continue
        if channel not in channel_map:
            channel_map[channel] = {"last_week": 0, "this_week": 0}
        channel_map[channel][period] = count

    categories = sorted(
        channel_map.keys(),
        key=lambda item: channel_map[item]["this_week"],
        reverse=True,
    )

    if not categories:
        categories = ["NO DATA"]
        last_week_values = [0]
        this_week_values = [0]
    else:
        last_week_values = [channel_map[channel]["last_week"] for channel in categories]
        this_week_values = [channel_map[channel]["this_week"] for channel in categories]

    subtitle = (
        "Transactions by platform channel | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return PlatformChannelGrowthSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_sales_count_by_channel_projection(
    collection: Collection,
    top_channels: int = 6,
) -> SalesCountByChannelProjectionSlideData:
    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {"$match": {"txn_at": {"$ne": None}}},
        {
            "$project": {
                "year": {"$year": "$txn_at"},
                "channel": {
                    "$toUpper": {
                        "$trim": {
                            "input": {"$ifNull": ["$platform", "UNKNOWN"]}
                        }
                    }
                },
            }
        },
        {"$match": {"channel": {"$nin": ["", "UNKNOWN"]}}},
        {"$group": {"_id": {"year": "$year", "channel": "$channel"}, "count": {"$sum": 1}}},
        {"$sort": {"_id.year": 1}},
    ]

    year_channel_counts: dict[int, dict[str, int]] = {}
    channel_totals: dict[str, int] = {}

    for row in collection.aggregate(pipeline):
        year = int(row.get("_id", {}).get("year", 0))
        channel = str(row.get("_id", {}).get("channel", "UNKNOWN"))
        count = int(row.get("count", 0))
        if year < 2000 or not channel or channel == "UNKNOWN":
            continue

        if year not in year_channel_counts:
            year_channel_counts[year] = {}
        year_channel_counts[year][channel] = count
        channel_totals[channel] = channel_totals.get(channel, 0) + count

    if not year_channel_counts:
        return SalesCountByChannelProjectionSlideData(
            subtitle="Sales count by channel (projection over time) | Yearly trend by platform",
            categories=["NO DATA"],
            series=[{"name": "NO DATA", "values": [0]}],
        )

    years = sorted(year_channel_counts.keys())
    categories = [str(year) for year in years]

    top_channel_names = [
        channel
        for channel, _ in sorted(channel_totals.items(), key=lambda item: item[1], reverse=True)[:top_channels]
    ]

    series: list[dict[str, list[int]]] = []
    for channel in top_channel_names:
        values = [year_channel_counts[year].get(channel, 0) for year in years]
        series.append({"name": channel, "values": values})

    return SalesCountByChannelProjectionSlideData(
        subtitle="Sales count by channel (projection over time) | Yearly trend by platform",
        categories=categories,
        series=series,
    )


def build_daily_sales_count(collection: Collection) -> DailySalesCountSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)
    previous_week_end = current_week_start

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
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        True,
                        False,
                    ]
                },
                "day_of_week": {"$dayOfWeek": "$txn_at"},
            }
        },
        {
            "$group": {
                "_id": {
                    "day_of_week": "$day_of_week",
                    "is_current_week": "$is_current_week",
                },
                "count": {"$sum": 1},
            }
        },
    ]

    day_names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    last_week_counts = {i: 0 for i in range(1, 8)}
    this_week_counts = {i: 0 for i in range(1, 8)}

    for row in collection.aggregate(pipeline):
        day_of_week = int(row.get("_id", {}).get("day_of_week", 0))
        is_current_week = bool(row.get("_id", {}).get("is_current_week", False))
        count = int(row.get("count", 0))

        if 1 <= day_of_week <= 7:
            if is_current_week:
                this_week_counts[day_of_week] = count
            else:
                last_week_counts[day_of_week] = count

    categories = [day_names[i - 1] for i in range(1, 8)]
    last_week_values = [last_week_counts[i] for i in range(1, 8)]
    this_week_values = [this_week_counts[i] for i in range(1, 8)]

    subtitle = (
        "Daily sales count | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return DailySalesCountSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_transaction_success_rate_by_channel(
    collection: Collection,
) -> TransactionSuccessRateByChannelSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        True,
                        False,
                    ]
                },
                "channel": {
                    "$toUpper": {
                        "$trim": {
                            "input": {"$ifNull": ["$platform", "UNKNOWN"]}
                        }
                    }
                },
                "is_success": {"$cond": [_success_condition(), 1, 0]},
            }
        },
        {"$match": {"channel": {"$nin": ["", "UNKNOWN"]}}},
        {
            "$group": {
                "_id": {
                    "channel": "$channel",
                    "is_current_week": "$is_current_week",
                },
                "total": {"$sum": 1},
                "successful": {"$sum": "$is_success"},
            }
        },
    ]

    last_week_data: dict[str, tuple[int, int]] = {}
    this_week_data: dict[str, tuple[int, int]] = {}

    for row in collection.aggregate(pipeline):
        channel = str(row.get("_id", {}).get("channel", ""))
        is_current = bool(row.get("_id", {}).get("is_current_week", False))
        total = int(row.get("total", 0))
        successful = int(row.get("successful", 0))
        if not channel:
            continue
        if is_current:
            this_week_data[channel] = (successful, total)
        else:
            last_week_data[channel] = (successful, total)

    all_channels = sorted(
        set(last_week_data.keys()) | set(this_week_data.keys())
    )

    categories = all_channels
    last_week_values = [
        round((last_week_data[ch][0] / last_week_data[ch][1]) * 100, 1)
        if ch in last_week_data and last_week_data[ch][1] > 0
        else 0.0
        for ch in categories
    ]
    this_week_values = [
        round((this_week_data[ch][0] / this_week_data[ch][1]) * 100, 1)
        if ch in this_week_data and this_week_data[ch][1] > 0
        else 0.0
        for ch in categories
    ]

    subtitle = (
        "Transaction success rate by channel | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return TransactionSuccessRateByChannelSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_channel_by_util_stacked(
    collection: Collection,
    top_channels: int = 6,
) -> ChannelByUtilSlideData:
    _, current_week_start, current_week_end = _get_week_bounds(collection)

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": current_week_start, "$lt": current_week_end},
            }
        },
        {
            "$project": {
                "util": {
                    "$toUpper": {
                        "$trim": {"input": {"$ifNull": ["$util", "UNKNOWN"]}}
                    }
                },
                "channel": {
                    "$toUpper": {
                        "$trim": {"input": {"$ifNull": ["$platform", "UNKNOWN"]}}
                    }
                },
            }
        },
        {"$match": {"util": {"$nin": ["", "UNKNOWN"]}, "channel": {"$nin": ["", "UNKNOWN"]}}},
        {
            "$group": {
                "_id": {"util": "$util", "channel": "$channel"},
                "count": {"$sum": 1},
            }
        },
        {"$sort": {"_id.util": 1, "count": -1}},
    ]

    util_channel_counts: dict[str, dict[str, int]] = {}
    channel_totals: dict[str, int] = {}

    for row in collection.aggregate(pipeline):
        util = str(row.get("_id", {}).get("util", ""))
        channel = str(row.get("_id", {}).get("channel", ""))
        count = int(row.get("count", 0))
        if not util or not channel:
            continue

        if util not in util_channel_counts:
            util_channel_counts[util] = {}
        util_channel_counts[util][channel] = count
        channel_totals[channel] = channel_totals.get(channel, 0) + count

    if not util_channel_counts:
        return ChannelByUtilSlideData(
            subtitle=(
                "Channel by util | "
                f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y}"
            ),
            categories=["NO DATA"],
            series=[{"name": "NO DATA", "values": [0]}],
        )

    categories = sorted(util_channel_counts.keys())
    top_channel_names = [
        channel
        for channel, _ in sorted(channel_totals.items(), key=lambda item: item[1], reverse=True)[:top_channels]
    ]

    series: list[dict[str, list[int]]] = []
    for channel in top_channel_names:
        values = [util_channel_counts[util].get(channel, 0) for util in categories]
        series.append({"name": channel, "values": values})

    return ChannelByUtilSlideData(
        subtitle=(
            "Channel by util | "
            f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y}"
        ),
        categories=categories,
        series=series,
    )


def build_channel_insights(
    collection: Collection,
) -> ChannelInsightsSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "channel": {
                    "$toUpper": {
                        "$trim": {"input": {"$ifNull": ["$platform", "UNKNOWN"]}}
                    }
                },
                "user": _user_key_expression(),
            }
        },
        {"$match": {"channel": {"$nin": ["", "UNKNOWN"]}}},
        {
            "$group": {
                "_id": {
                    "channel": "$channel",
                    "is_current_week": "$is_current_week",
                },
                "users": {"$addToSet": "$user"},
                "count": {"$sum": 1},
            }
        },
    ]

    previous_channels: dict[str, set[str]] = {}
    current_channels: dict[str, set[str]] = {}
    previous_counts: dict[str, int] = {}
    current_counts: dict[str, int] = {}

    for row in collection.aggregate(pipeline):
        channel = str(row.get("_id", {}).get("channel", ""))
        is_current = bool(row.get("_id", {}).get("is_current_week", False))
        users = _non_empty_set(row.get("users", []))
        count = int(row.get("count", 0))
        if not channel:
            continue
        if is_current:
            current_channels[channel] = users
            current_counts[channel] = count
        else:
            previous_channels[channel] = users
            previous_counts[channel] = count

    def _display_channel(channel_name: str) -> str:
        normalized = channel_name.replace("_", " ").strip()
        if not normalized:
            return "N/A"
        if len(normalized) <= 3:
            return normalized.upper()
        return normalized.title()

    new_channels = sorted(set(current_channels.keys()) - set(previous_channels.keys()))
    new_channel_users = sum(
        len(current_channels.get(ch, set())) for ch in new_channels
    )

    growth_candidates = []
    for channel in current_channels.keys():
        prev_count = previous_counts.get(channel, 0)
        curr_count = current_counts.get(channel, 0)
        if prev_count == 0 and curr_count > 0:
            growth_pct = 100.0
        elif prev_count == 0:
            growth_pct = 0.0
        else:
            growth_pct = ((curr_count - prev_count) / prev_count) * 100
        if growth_pct > 0:
            growth_candidates.append((channel, growth_pct, curr_count))

    top_growth_channel = ""
    if growth_candidates:
        top_growth_channel = max(
            growth_candidates,
            key=lambda item: (item[1], item[2]),
        )[0]

    current_most_used = max(
        current_counts.items(),
        key=lambda item: (item[1], item[0]),
        default=("", 0),
    )[0]

    return ChannelInsightsSlideData(
        subtitle=(
            "Channel insights | "
            f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
            "vs previous week"
        ),
        users_new_channel=str(new_channel_users) if new_channel_users > 0 else "0",
        top_channel_growth=_display_channel(top_growth_channel) if top_growth_channel else "N/A",
        current_most_used_channel=_display_channel(current_most_used) if current_most_used else "N/A",
    )


def build_channel_analytics_highlights(
    collection: Collection,
) -> ChannelAnalyticsHighlightsSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "channel": {
                    "$toUpper": {
                        "$trim": {"input": {"$ifNull": ["$platform", "UNKNOWN"]}}
                    }
                },
            }
        },
        {"$match": {"channel": {"$nin": ["", "UNKNOWN"]}}},
        {
            "$group": {
                "_id": {
                    "channel": "$channel",
                    "is_current_week": "$is_current_week",
                },
                "count": {"$sum": 1},
            }
        },
    ]

    previous_counts: dict[str, int] = {}
    current_counts: dict[str, int] = {}

    for row in collection.aggregate(pipeline):
        channel = str(row.get("_id", {}).get("channel", ""))
        is_current = bool(row.get("_id", {}).get("is_current_week", False))
        count = int(row.get("count", 0))
        if not channel:
            continue
        if is_current:
            current_counts[channel] = count
        else:
            previous_counts[channel] = count

    def _display_channel(channel_name: str) -> str:
        normalized = channel_name.replace("_", " ").strip()
        if not normalized:
            return "N/A"
        if len(normalized) <= 3:
            return normalized.upper()
        return normalized.title()

    all_channels = sorted(set(previous_counts.keys()) | set(current_counts.keys()))

    if not all_channels:
        return ChannelAnalyticsHighlightsSlideData(
            subtitle=(
                "Channel analytics | "
                f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
                "vs previous week"
            ),
            most_used_channel_from_last_week="N/A",
            channels_with_uptrend="NONE",
            channel_with_downtrend="NONE",
        )

    most_used_last = max(
        previous_counts.items(),
        key=lambda item: (item[1], item[0]),
        default=("N/A", 0),
    )[0]

    uptrend_candidates: list[tuple[str, float, int]] = []
    downtrend_candidates: list[tuple[str, float, int]] = []

    for channel in all_channels:
        previous_value = previous_counts.get(channel, 0)
        current_value = current_counts.get(channel, 0)

        if previous_value == 0 and current_value > 0:
            wow_pct = 100.0
        elif previous_value == 0:
            wow_pct = 0.0
        else:
            wow_pct = ((current_value - previous_value) / previous_value) * 100

        if wow_pct > 0:
            uptrend_candidates.append((channel, wow_pct, current_value))
        elif wow_pct < 0:
            downtrend_candidates.append((channel, wow_pct, current_value))

    uptrend_channels = [
        channel
        for channel, _, _ in sorted(
            uptrend_candidates,
            key=lambda item: (item[1], item[2]),
            reverse=True,
        )
    ]

    downtrend_channels = [
        channel
        for channel, _, _ in sorted(
            downtrend_candidates,
            key=lambda item: (item[1], item[2]),
        )
    ]

    uptrend_text = "NONE"
    if uptrend_channels:
        displayed_uptrend = [_display_channel(channel) for channel in uptrend_channels[:2]]
        uptrend_text = "\n".join(displayed_uptrend)

    downtrend_text = "NONE"
    if downtrend_channels:
        downtrend_text = _display_channel(downtrend_channels[0])

    return ChannelAnalyticsHighlightsSlideData(
        subtitle=(
            "Channel analytics | "
            f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
            "vs previous week"
        ),
        most_used_channel_from_last_week=_display_channel(most_used_last),
        channels_with_uptrend=uptrend_text,
        channel_with_downtrend=downtrend_text,
    )


def build_user_dynamics(collection: Collection) -> UserDynamicsSlideData:
    stats = _build_core_week_stats(collection)

    previous_users_count = float(len(stats.previous_users))
    current_users_count = float(len(stats.current_users))

    returning_users_count = len(stats.current_users & stats.previous_users)
    churned_users_count = len(stats.previous_users - stats.current_users)
    churn_rate = (churned_users_count / previous_users_count * 100) if previous_users_count else 0.0

    # Format user growth like KPI cards: "CURRENT_VALUE +/-PERCENTAGE%"
    change = current_users_count - previous_users_count
    percentage = ((change / previous_users_count) * 100) if previous_users_count else 0.0
    sign = "+" if percentage >= 0 else ""
    user_growth_text = f"{_format_count(current_users_count)} {sign}{percentage:.1f}%"

    subtitle = (
        "User dynamics | "
        f"{stats.current_week_start:%d %b %Y} to {(stats.current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return UserDynamicsSlideData(
        subtitle=subtitle,
        user_growth_last_vs_this_week=user_growth_text,
        returning_users=_format_count(float(returning_users_count)),
        churn_rate=f"{churn_rate:.1f}%",
    )


def build_total_users_trend(collection: Collection) -> TotalUsersTrendSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "is_current_week": {
                    "$cond": [
                        {"$gte": ["$txn_at", current_week_start]},
                        True,
                        False,
                    ]
                },
                "day_of_week": {"$dayOfWeek": "$txn_at"},
                "user_key": _user_key_expression(),
            }
        },
        {
            "$group": {
                "_id": {
                    "day_of_week": "$day_of_week",
                    "is_current_week": "$is_current_week",
                },
                "users": {"$addToSet": "$user_key"},
            }
        },
    ]

    day_names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    last_week_counts = {i: 0 for i in range(1, 8)}
    this_week_counts = {i: 0 for i in range(1, 8)}

    for row in collection.aggregate(pipeline):
        day_of_week = int(row.get("_id", {}).get("day_of_week", 0))
        is_current_week = bool(row.get("_id", {}).get("is_current_week", False))
        users = _non_empty_set(row.get("users", []))

        if 1 <= day_of_week <= 7:
            if is_current_week:
                this_week_counts[day_of_week] = len(users)
            else:
                last_week_counts[day_of_week] = len(users)

    categories = [day_names[i - 1] for i in range(1, 8)]
    last_week_values = [last_week_counts[i] for i in range(1, 8)]
    this_week_values = [this_week_counts[i] for i in range(1, 8)]

    subtitle = (
        "Total users by day | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return TotalUsersTrendSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_user_usage_by_util(collection: Collection) -> UserUsageByUtilSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "util": {
                    "$toUpper": {
                        "$trim": {
                            "input": {"$ifNull": ["$util", "UNKNOWN"]}
                        }
                    }
                },
                "user_key": _user_key_expression(),
            }
        },
        {"$match": {"util": {"$nin": ["", "UNKNOWN"]}}},
        {
            "$group": {
                "_id": {
                    "period": "$period",
                    "util": "$util",
                },
                "users": {"$addToSet": "$user_key"},
            }
        },
    ]

    util_map: dict[str, dict[str, int]] = {}
    for row in collection.aggregate(pipeline):
        util = str(row.get("_id", {}).get("util", "UNKNOWN"))
        period = str(row.get("_id", {}).get("period", "last_week"))
        users = _non_empty_set(row.get("users", []))
        if not util or util == "UNKNOWN":
            continue

        if util not in util_map:
            util_map[util] = {"last_week": 0, "this_week": 0}
        util_map[util][period] = len(users)

    categories = sorted(
        util_map.keys(),
        key=lambda item: util_map[item]["this_week"],
        reverse=True,
    )

    if not categories:
        categories = ["NO DATA"]
        last_week_values = [0]
        this_week_values = [0]
    else:
        last_week_values = [util_map[util]["last_week"] for util in categories]
        this_week_values = [util_map[util]["this_week"] for util in categories]

    subtitle = (
        "User usage by util | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return UserUsageByUtilSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_utility_distribution(collection: Collection) -> UtilityDistributionSlideData:
    _, current_week_start, current_week_end = _get_week_bounds(collection)

    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {
            "$match": {
                "txn_at": {"$gte": current_week_start, "$lt": current_week_end},
            }
        },
        {
            "$project": {
                "util": {
                    "$toUpper": {
                        "$trim": {"input": {"$ifNull": ["$util", "UNKNOWN"]}}
                    }
                }
            }
        },
        {"$group": {"_id": "$util", "count": {"$sum": 1}}},
        {"$match": {"_id": {"$ne": ""}}},
        {"$sort": {"count": -1, "_id": 1}},
    ]

    rows = list(collection.aggregate(pipeline))
    categories = [str(row.get("_id", "UNKNOWN")) for row in rows]
    values = [int(row.get("count", 0)) for row in rows]

    if not categories:
        categories = ["NO DATA"]
        values = [1]

    subtitle = (
        "Transactions by util | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y}"
    )
    return UtilityDistributionSlideData(subtitle=subtitle, categories=categories, values=values)


def build_customer_behaviour(collection: Collection) -> CustomerBehaviourSlideData:
    stats = _build_core_week_stats(collection)

    current_users_count = float(len(stats.current_users))
    previous_users_count = float(len(stats.previous_users))

    current_transactions_per_user = (
        stats.current_transactions / current_users_count if current_users_count else 0.0
    )
    previous_transactions_per_user = (
        stats.previous_transactions / previous_users_count if previous_users_count else 0.0
    )

    current_arpu = stats.current_tpv / current_users_count if current_users_count else 0.0
    previous_arpu = stats.previous_tpv / previous_users_count if previous_users_count else 0.0

    new_users = len(stats.current_users - stats.previous_users)
    returning_users = len(stats.current_users & stats.previous_users)

    metrics = {
        "Transactions per User": (
            f"{_format_number(current_transactions_per_user)} "
            f"{_percentage_change_text(current_transactions_per_user, previous_transactions_per_user)}"
        ),
        "ARPU": (
            f"{_format_currency(current_arpu)} "
            f"{_percentage_change_text(current_arpu, previous_arpu)}"
        ),
        "New vs Returning Users": f"{new_users}:{returning_users}",
    }

    subtitle = (
        "Customer behaviour | "
        f"{stats.current_week_start:%d %b %Y} to {(stats.current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )
    return CustomerBehaviourSlideData(subtitle=subtitle, metrics=metrics)


def build_merchant_performance(
    collection: Collection,
    top_n: int = 10,
) -> MerchantPerformanceSlideData:
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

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
                "merchant": _merchant_key_expression(),
                "amount": _amount_expression(),
            }
        },
        {"$match": {"merchant": {"$ne": ""}}},
        {
            "$group": {
                "_id": {"period": "$period", "merchant": "$merchant"},
                "tpv": {"$sum": "$amount"},
            }
        },
    ]

    merchant_map: dict[str, dict[str, float]] = {}
    for row in collection.aggregate(pipeline):
        merchant = str(row.get("_id", {}).get("merchant", "UNKNOWN"))
        period = str(row.get("_id", {}).get("period", "last_week"))
        tpv = float(row.get("tpv", 0.0))
        if merchant not in merchant_map:
            merchant_map[merchant] = {"last_week": 0.0, "this_week": 0.0}
        merchant_map[merchant][period] = tpv

    categories = sorted(
        merchant_map.keys(),
        key=lambda key: merchant_map[key]["this_week"],
        reverse=True,
    )[:top_n]

    if not categories:
        categories = ["NO DATA"]
        last_week_values = [0.0]
        this_week_values = [0.0]
    else:
        last_week_values = [merchant_map[item]["last_week"] for item in categories]
        this_week_values = [merchant_map[item]["this_week"] for item in categories]

    subtitle = (
        "Top merchants by TPV | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return MerchantPerformanceSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def _collect_distinct_merchants(
    collection: Collection,
    start: datetime,
    end: datetime,
) -> set[str]:
    """Return the set of distinct merchant keys that transacted in [start, end)."""
    pipeline = [
        {"$addFields": {"txn_at": _transaction_date_expression()}},
        {"$match": {"txn_at": {"$gte": start, "$lt": end}}},
        {"$project": {"merchant": _merchant_key_expression()}},
        {"$match": {"merchant": {"$ne": ""}}},
        {"$group": {"_id": None, "merchants": {"$addToSet": "$merchant"}}},
    ]
    result = list(collection.aggregate(pipeline))
    return _non_empty_set(result[0].get("merchants", []) if result else [])


def build_merchant_activity_metrics(collection: Collection) -> MerchantActivitySlideData:
    """Build merchant activity KPI metrics (active vs inactive by transaction status)."""
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)
    two_weeks_ago_start = previous_week_start - timedelta(days=7)

    # Distinct merchants per window
    current_active = _collect_distinct_merchants(collection, current_week_start, current_week_end)
    previous_active = _collect_distinct_merchants(collection, previous_week_start, current_week_start)
    two_weeks_ago_active = _collect_distinct_merchants(collection, two_weeks_ago_start, previous_week_start)

    active_merchants_this_week = float(len(current_active))
    active_merchants_last_week = float(len(previous_active))

    # Inactive = transacted in previous window but NOT in the current window (dropped off)
    inactive_merchants_this_week = float(len(previous_active - current_active))
    inactive_merchants_last_week = float(len(two_weeks_ago_active - previous_active))

    active_text = (
        f"{_format_count(active_merchants_this_week)} "
        f"{_percentage_change_text(active_merchants_this_week, active_merchants_last_week)}"
    )
    inactive_text = (
        f"{_format_count(inactive_merchants_this_week)} "
        f"{_percentage_change_text(inactive_merchants_this_week, inactive_merchants_last_week)}"
    )

    metrics = {
        "Active Merchants": active_text,
        "Inactive Merchants": inactive_text,
    }

    subtitle = (
        "Merchant Activity Status | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return MerchantActivitySlideData(
        subtitle=subtitle,
        metrics=metrics,
    )


def build_transfer_operational_kpis(collection: Collection) -> TransferOperationalKpiSlideData:
    """Build week-over-week transfer operational KPI cards from bill payment transactions."""
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    def _created_date_expression() -> dict:
        return {
            "$switch": {
                "branches": [
                    {
                        "case": {"$eq": [{"$type": "$createdAt"}, "date"]},
                        "then": "$createdAt",
                    },
                    {
                        "case": {
                            "$and": [
                                {"$eq": [{"$type": "$createdAt"}, "string"]},
                                {"$gt": [{"$strLenCP": {"$trim": {"input": "$createdAt"}}}, 0]},
                            ]
                        },
                        "then": {
                            "$dateFromString": {
                                "dateString": "$createdAt",
                                "onError": None,
                                "onNull": None,
                            }
                        },
                    },
                    {
                        "case": {
                            "$and": [
                                {"$eq": [{"$type": "$date_created"}, "string"]},
                                {"$gt": [{"$strLenCP": {"$trim": {"input": "$date_created"}}}, 0]},
                            ]
                        },
                        "then": {
                            "$dateFromString": {
                                "dateString": "$date_created",
                                "format": "%Y-%m-%d %H:%M:%S",
                                "onError": None,
                                "onNull": None,
                            }
                        },
                    },
                ],
                "default": None,
            }
        }

    def _completed_date_expression() -> dict:
        return {
            "$switch": {
                "branches": [
                    {
                        "case": {"$eq": [{"$type": "$date_completed"}, "date"]},
                        "then": "$date_completed",
                    },
                    {
                        "case": {
                            "$and": [
                                {"$eq": [{"$type": "$date_completed"}, "string"]},
                                {"$gt": [{"$strLenCP": {"$trim": {"input": "$date_completed"}}}, 0]},
                            ]
                        },
                        "then": {
                            "$dateFromString": {
                                "dateString": "$date_completed",
                                "format": "%Y-%m-%d %H:%M:%S",
                                "onError": None,
                                "onNull": None,
                            }
                        },
                    },
                ],
                "default": None,
            }
        }

    pipeline = [
        {
            "$addFields": {
                "txn_at": _transaction_date_expression(),
                "created_at_resolved": _created_date_expression(),
                "completed_at_resolved": _completed_date_expression(),
                "status_lower": {"$toLower": {"$ifNull": ["$status", ""]}},
            }
        },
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
                "status_lower": 1,
                "is_success": {
                    "$in": [
                        "$status_lower",
                        ["fulfilled", "successful", "success", "completed"],
                    ]
                },
                "is_pending": {
                    "$in": [
                        "$status_lower",
                        ["pending", "in-progress", "processing"],
                    ]
                },
                "processing_seconds": {
                    "$cond": [
                        {
                            "$and": [
                                {"$ne": ["$created_at_resolved", None]},
                                {"$ne": ["$completed_at_resolved", None]},
                                {"$gte": ["$completed_at_resolved", "$created_at_resolved"]},
                            ]
                        },
                        {
                            "$divide": [
                                {
                                    "$subtract": [
                                        "$completed_at_resolved",
                                        "$created_at_resolved",
                                    ]
                                },
                                1000,
                            ]
                        },
                        None,
                    ]
                },
                "pending_gt_24h": {
                    "$cond": [
                        {
                            "$and": [
                                {
                                    "$in": [
                                        "$status_lower",
                                        ["pending", "in-progress", "processing"],
                                    ]
                                },
                                {"$ne": ["$created_at_resolved", None]},
                                {
                                    "$gt": [
                                        {
                                            "$divide": [
                                                {
                                                    "$subtract": [
                                                        {
                                                            "$cond": [
                                                                {"$gte": ["$txn_at", current_week_start]},
                                                                current_week_end,
                                                                current_week_start,
                                                            ]
                                                        },
                                                        "$created_at_resolved",
                                                    ]
                                                },
                                                3600000,
                                            ]
                                        },
                                        24,
                                    ]
                                },
                            ]
                        },
                        1,
                        0,
                    ]
                },
            }
        },
        {
            "$group": {
                "_id": "$period",
                "total": {"$sum": 1},
                "successful": {"$sum": {"$cond": ["$is_success", 1, 0]}},
                "pending": {"$sum": {"$cond": ["$is_pending", 1, 0]}},
                "failed": {
                    "$sum": {
                        "$cond": [
                            {
                                "$and": [
                                    {"$not": ["$is_success"]},
                                    {"$not": ["$is_pending"]},
                                ]
                            },
                            1,
                            0,
                        ]
                    }
                },
                "processing_seconds_sum": {
                    "$sum": {
                        "$cond": [
                            {"$ne": ["$processing_seconds", None]},
                            "$processing_seconds",
                            0,
                        ]
                    }
                },
                "processing_seconds_count": {
                    "$sum": {
                        "$cond": [
                            {"$ne": ["$processing_seconds", None]},
                            1,
                            0,
                        ]
                    }
                },
                "pending_gt_24h": {"$sum": "$pending_gt_24h"},
            }
        },
    ]

    grouped = {row.get("_id"): row for row in collection.aggregate(pipeline, allowDiskUse=True)}
    this_week = grouped.get("this_week", {})
    last_week = grouped.get("last_week", {})

    this_total = float(this_week.get("total", 0))
    last_total = float(last_week.get("total", 0))
    this_success = float(this_week.get("successful", 0))
    last_success = float(last_week.get("successful", 0))
    this_failed = float(this_week.get("failed", 0))
    last_failed = float(last_week.get("failed", 0))
    this_pending = float(this_week.get("pending", 0))
    last_pending = float(last_week.get("pending", 0))
    this_pending_gt_24h = float(this_week.get("pending_gt_24h", 0))
    last_pending_gt_24h = float(last_week.get("pending_gt_24h", 0))

    this_failure_rate = (this_failed / this_total * 100) if this_total else 0.0
    last_failure_rate = (last_failed / last_total * 100) if last_total else 0.0

    this_pending_rate = (this_pending / this_total * 100) if this_total else 0.0
    last_pending_rate = (last_pending / last_total * 100) if last_total else 0.0

    this_processing_count = float(this_week.get("processing_seconds_count", 0))
    last_processing_count = float(last_week.get("processing_seconds_count", 0))
    this_processing_sum = float(this_week.get("processing_seconds_sum", 0))
    last_processing_sum = float(last_week.get("processing_seconds_sum", 0))

    this_avg_minutes = (this_processing_sum / this_processing_count / 60) if this_processing_count else 0.0
    last_avg_minutes = (last_processing_sum / last_processing_count / 60) if last_processing_count else 0.0

    def _format_duration_compact(minutes: float) -> str:
        if minutes >= 60:
            return f"{minutes / 60:.1f}h"
        return f"{minutes:.1f}m"

    metrics = {
        "Total Transfers": (
            f"{_format_count(this_total)} {_percentage_change_text(this_total, last_total)}"
        ),
        "Successful Transactions": (
            f"{_format_count(this_success)} {_percentage_change_text(this_success, last_success)}"
        ),
        "Failed Transactions": (
            f"{_format_count(this_failed)} {_percentage_change_text(this_failed, last_failed)}"
        ),
        "Pending Transactions": (
            f"{_format_count(this_pending)} {_percentage_change_text(this_pending, last_pending)}"
        ),
        "Failure Rate": (
            f"{this_failure_rate:.1f}% {_percentage_change_text(this_failure_rate, last_failure_rate)}"
        ),
        "Pending Rate": (
            f"{this_pending_rate:.1f}% {_percentage_change_text(this_pending_rate, last_pending_rate)}"
        ),
        "Avg Processing Time": (
            f"{_format_duration_compact(this_avg_minutes)} {_percentage_change_text(this_avg_minutes, last_avg_minutes)}"
        ),
        "Pending >24hrs": (
            f"{_format_count(this_pending_gt_24h)} {_percentage_change_text(this_pending_gt_24h, last_pending_gt_24h)}"
        ),
    }

    subtitle = (
        "Bill payment transfer operations KPI | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return TransferOperationalKpiSlideData(
        subtitle=subtitle,
        metrics=metrics,
    )


# ---------------------------------------------------------------------------
# Top 10 Merchants by Failure Rate
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TopMerchantFailureRateSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


def build_top_10_merchant_failure_rate(
    collection: Collection,
    limit: int = 10,
) -> TopMerchantFailureRateSlideData:
    """
    Failure rate (%) for the top 10 merchants ranked by this-week failure count.

    A transaction is a failure when status is NOT in [fulfilled, successful, success,
    completed, in-progress, pending].  business_name is used as the merchant label.
    """
    date_expr = _transaction_date_expression()
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(collection)

    pipeline = [
        {"$addFields": {"txn_at": date_expr}},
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
                "business_name": {
                    "$trim": {
                        "input": {
                            "$toString": {
                                "$ifNull": ["$business_name", "$merchant_id"]
                            }
                        }
                    }
                },
                "is_failed": {
                    "$cond": [
                        {
                            "$not": [
                                {
                                    "$in": [
                                        {"$toLower": {"$ifNull": ["$status", ""]}},
                                        [
                                            "fulfilled",
                                            "successful",
                                            "success",
                                            "completed",
                                            "in-progress",
                                            "pending",
                                        ],
                                    ]
                                }
                            ]
                        },
                        1,
                        0,
                    ]
                },
            }
        },
        {
            "$group": {
                "_id": {"business_name": "$business_name", "period": "$period"},
                "total": {"$sum": 1},
                "failed": {"$sum": "$is_failed"},
            }
        },
        {
            "$group": {
                "_id": "$_id.business_name",
                "this_week_total": {
                    "$sum": {
                        "$cond": [{"$eq": ["$_id.period", "this_week"]}, "$total", 0]
                    }
                },
                "this_week_failed": {
                    "$sum": {
                        "$cond": [{"$eq": ["$_id.period", "this_week"]}, "$failed", 0]
                    }
                },
                "last_week_total": {
                    "$sum": {
                        "$cond": [{"$eq": ["$_id.period", "last_week"]}, "$total", 0]
                    }
                },
                "last_week_failed": {
                    "$sum": {
                        "$cond": [{"$eq": ["$_id.period", "last_week"]}, "$failed", 0]
                    }
                },
            }
        },
        # Rank by this-week failure count descending
        {"$sort": {"this_week_failed": -1}},
        {"$limit": limit},
    ]

    rows = list(collection.aggregate(pipeline, allowDiskUse=True))

    categories: list[str] = []
    last_week_values: list[float] = []
    this_week_values: list[float] = []

    for row in rows:
        name = str(row.get("_id") or "Unknown").strip() or "Unknown"
        tw_total = int(row.get("this_week_total") or 0)
        tw_failed = int(row.get("this_week_failed") or 0)
        lw_total = int(row.get("last_week_total") or 0)
        lw_failed = int(row.get("last_week_failed") or 0)

        tw_rate = round((tw_failed / tw_total) * 100, 1) if tw_total > 0 else 0.0
        lw_rate = round((lw_failed / lw_total) * 100, 1) if lw_total > 0 else 0.0

        categories.append(name)
        last_week_values.append(lw_rate)
        this_week_values.append(tw_rate)

    if not categories:
        categories = ["No Data"]
        last_week_values = [0.0]
        this_week_values = [0.0]

    subtitle = (
        f"Top {limit} merchants by failure rate (%) | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return TopMerchantFailureRateSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )

