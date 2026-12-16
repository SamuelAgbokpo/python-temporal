from dataclasses import dataclass
from datetime import datetime, timedelta

from pymongo.collection import Collection


@dataclass(frozen=True)
class FirstSlideData:
    subtitle: str
    metrics: dict[str, str]


@dataclass(frozen=True)
class DailyTransactionsSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class DailyRevenueSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


@dataclass(frozen=True)
class DiscoDistributionSlideData:
    subtitle: str
    categories: list[str]
    values: list[int]


@dataclass(frozen=True)
class AgentPerformanceSlideData:
    subtitle: str
    headers: list[str]
    rows: list[list[str | int]]


@dataclass(frozen=True)
class UserUsageByDiscoSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[int]
    this_week_values: list[int]


@dataclass(frozen=True)
class TPVByDiscoSlideData:
    subtitle: str
    categories: list[str]
    last_week_values: list[float]
    this_week_values: list[float]


def _format_count(value: float) -> str:
    return f"{int(round(value)):,}"


def _format_currency(value: float) -> str:
    if value >= 1_000_000:
        return f"₦{value / 1_000_000:.2f}M"
    if value >= 1_000:
        return f"₦{value / 1_000:.1f}K"
    return f"₦{value:,.0f}"


def _format_currency_exact(value: float) -> str:
    return f"₦{value:,.0f}"


def _format_rate(value: float) -> str:
    return f"{value:.1f}%"


def _format_number(value: float, decimals: int = 2) -> str:
    return f"{value:.{decimals}f}"


def _wow(current: float, previous: float) -> float:
    if previous == 0:
        return 0.0
    return ((current - previous) / previous) * 100


def _percentage_change_text(current: float, previous: float) -> str:
    return f"{_wow(current, previous):+.1f}%"


def _count_non_empty(values: list[object]) -> float:
    return float(
        len(
            {
                str(item).strip()
                for item in values
                if item is not None and str(item).strip() != ""
            }
        )
    )


def _completed_at_expression() -> dict:
    return {
        "$switch": {
            "branches": [
                {
                    "case": {"$eq": [{"$type": "$date_completed"}, "date"]},
                    "then": "$date_completed",
                },
                {
                    "case": {"$eq": [{"$type": "$date_completed"}, "string"]},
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


def _base_completed_match(payment_method: str | None = None) -> dict:
    match = {
        "date_completed": {"$exists": True, "$ne": None},
    }
    if payment_method:
        match["payment_method"] = payment_method
    return match


def _get_week_bounds(
    collection: Collection,
    payment_method: str | None = None,
) -> tuple[datetime, datetime, datetime]:
    completed_at_expr = _completed_at_expression()

    latest_rows = list(
        collection.aggregate(
            [
                {
                    "$match": _base_completed_match(payment_method)
                },
                {"$addFields": {"completed_at": completed_at_expr}},
                {"$match": {"completed_at": {"$ne": None}}},
                {"$sort": {"completed_at": -1}},
                {"$limit": 1},
                {"$project": {"completed_at": 1}},
            ]
        )
    )

    if not latest_rows:
        raise ValueError(
            "No records with a valid date_completed value were found in the configured collection."
        )

    latest_completed_at: datetime = latest_rows[0]["completed_at"]
    current_week_start = (
        latest_completed_at - timedelta(days=latest_completed_at.weekday())
    ).replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    current_week_end = current_week_start + timedelta(days=7)
    previous_week_start = current_week_start - timedelta(days=7)

    return previous_week_start, current_week_start, current_week_end


def build_first_slide_data(
    collection: Collection,
    payment_method: str | None = None,
) -> FirstSlideData:
    completed_at_expr = _completed_at_expression()
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(
        collection,
        payment_method,
    )

    pipeline = [
        {
            "$match": _base_completed_match(payment_method)
        },
        {"$addFields": {"completed_at": completed_at_expr}},
        {
            "$match": {
                "completed_at": {
                    "$gte": previous_week_start,
                    "$lt": current_week_end,
                }
            }
        },
        {
            "$group": {
                "_id": {
                    "$cond": [
                        {"$gte": ["$completed_at", current_week_start]},
                        "current",
                        "previous",
                    ]
                },
                "transactions": {"$sum": 1},
                "successful": {
                    "$sum": {
                        "$cond": [
                            {
                                "$eq": [
                                    {"$toLower": {"$ifNull": ["$status", ""]}},
                                    "fulfilled",
                                ]
                            },
                            1,
                            0,
                        ]
                    }
                },
                "total_amount": {
                    "$sum": {
                        "$convert": {
                            "input": {"$ifNull": ["$actual_amount", "$amount"]},
                            "to": "double",
                            "onError": 0,
                            "onNull": 0,
                        }
                    }
                },
                "agents": {
                    "$addToSet": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": [
                                        "$adept_account_number",
                                        {"$ifNull": ["$terminal_id", "$receiver"]},
                                    ]
                                }
                            }
                        }
                    }
                },
                "customers": {
                    "$addToSet": {
                        "$trim": {
                            "input": {
                                "$toString": {
                                    "$ifNull": ["$meter_number", "$receiver"]
                                }
                            }
                        }
                    }
                },
            }
        },
    ]

    grouped = {
        row["_id"]: row
        for row in collection.aggregate(pipeline)
        if row.get("_id") in {"current", "previous"}
    }

    current = grouped.get("current", {})
    previous = grouped.get("previous", {})

    current_txn = float(current.get("transactions", 0))
    previous_txn = float(previous.get("transactions", 0))

    current_success = float(current.get("successful", 0))
    previous_success = float(previous.get("successful", 0))

    current_total_amount = float(current.get("total_amount", 0))
    previous_total_amount = float(previous.get("total_amount", 0))

    current_agents = _count_non_empty(current.get("agents", []))
    previous_agents = _count_non_empty(previous.get("agents", []))

    current_customers = _count_non_empty(current.get("customers", []))
    previous_customers = _count_non_empty(previous.get("customers", []))

    current_success_rate = (current_success / current_txn * 100) if current_txn else 0.0
    previous_success_rate = (previous_success / previous_txn * 100) if previous_txn else 0.0

    current_avg_ticket = (current_total_amount / current_txn) if current_txn else 0.0
    previous_avg_ticket = (previous_total_amount / previous_txn) if previous_txn else 0.0

    current_txn_per_agent = (current_txn / current_agents) if current_agents else 0.0
    previous_txn_per_agent = (previous_txn / previous_agents) if previous_agents else 0.0

    print(
        "[DEBUG] Weekly window:",
        f"current={current_week_start:%Y-%m-%d %H:%M:%S} -> {current_week_end:%Y-%m-%d %H:%M:%S}",
        f"previous={previous_week_start:%Y-%m-%d %H:%M:%S} -> {current_week_start:%Y-%m-%d %H:%M:%S}",
    )
    print(
        "[DEBUG] KPI raw values:",
        {
            "transactions": {"current": current_txn, "previous": previous_txn},
            "successful": {"current": current_success, "previous": previous_success},
            "success_rate": {
                "current": round(current_success_rate, 4),
                "previous": round(previous_success_rate, 4),
            },
            "total_amount": {
                "current": current_total_amount,
                "previous": previous_total_amount,
            },
            "average_ticket": {
                "current": current_avg_ticket,
                "previous": previous_avg_ticket,
            },
            "active_agents": {
                "current": current_agents,
                "previous": previous_agents,
            },
            "unique_customers": {
                "current": current_customers,
                "previous": previous_customers,
            },
            "transactions_per_agent": {
                "current": round(current_txn_per_agent, 4),
                "previous": round(previous_txn_per_agent, 4),
            },
        },
    )

    metrics = {
        "Total Transactions": (
            f"{_format_count(current_txn)} "
            f"{_percentage_change_text(current_txn, previous_txn)}"
        ),
        "Total Payment Volume": (
            f"{_format_currency(current_total_amount)} "
            f"{_percentage_change_text(current_total_amount, previous_total_amount)}"
        ),
        "Average Ticket Size": (
            f"{_format_currency(current_avg_ticket)} "
            f"{_percentage_change_text(current_avg_ticket, previous_avg_ticket)}"
        ),
        "Active Agents": (
            f"{_format_count(current_agents)} "
            f"{_percentage_change_text(current_agents, previous_agents)}"
        ),
        "Success Rate": (
            f"{_format_rate(current_success_rate)} "
            f"{_percentage_change_text(current_success_rate, previous_success_rate)}"
        ),
        "Unique Customers": (
            f"{_format_count(current_customers)} "
            f"{_percentage_change_text(current_customers, previous_customers)}"
        ),
        "Transactions / Agent": (
            f"{_format_number(current_txn_per_agent)} "
            f"{_percentage_change_text(current_txn_per_agent, previous_txn_per_agent)}"
        ),
    }

    subtitle = (
        "Transactions | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return FirstSlideData(subtitle=subtitle, metrics=metrics)


def build_second_slide_daily_transactions(
    collection: Collection,
    payment_method: str | None = None,
) -> DailyTransactionsSlideData:
    completed_at_expr = _completed_at_expression()
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(
        collection,
        payment_method,
    )

    pipeline = [
        {
            "$match": _base_completed_match(payment_method)
        },
        {"$addFields": {"completed_at": completed_at_expr}},
        {
            "$match": {
                "completed_at": {
                    "$gte": previous_week_start,
                    "$lt": current_week_end,
                }
            }
        },
        {
            "$group": {
                "_id": {
                    "period": {
                        "$cond": [
                            {"$gte": ["$completed_at", current_week_start]},
                            "this_week",
                            "last_week",
                        ]
                    },
                    "day": {"$isoDayOfWeek": "$completed_at"},
                },
                "count": {"$sum": 1},
            }
        },
    ]

    this_week_values = [0] * 7
    last_week_values = [0] * 7

    for row in collection.aggregate(pipeline):
        period = row.get("_id", {}).get("period")
        day = int(row.get("_id", {}).get("day", 0))
        count = int(row.get("count", 0))

        if day < 1 or day > 7:
            continue

        index = day - 1
        if period == "this_week":
            this_week_values[index] = count
        elif period == "last_week":
            last_week_values[index] = count

    subtitle = (
        "Transactions by day | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return DailyTransactionsSlideData(
        subtitle=subtitle,
        categories=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_third_slide_daily_revenue(
    collection: Collection,
    payment_method: str | None = None,
) -> DailyRevenueSlideData:
    completed_at_expr = _completed_at_expression()
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(
        collection,
        payment_method,
    )

    pipeline = [
        {
            "$match": _base_completed_match(payment_method)
        },
        {"$addFields": {"completed_at": completed_at_expr}},
        {
            "$match": {
                "completed_at": {
                    "$gte": previous_week_start,
                    "$lt": current_week_end,
                }
            }
        },
        {
            "$group": {
                "_id": {
                    "period": {
                        "$cond": [
                            {"$gte": ["$completed_at", current_week_start]},
                            "this_week",
                            "last_week",
                        ]
                    },
                    "day": {"$isoDayOfWeek": "$completed_at"},
                },
                "revenue": {
                    "$sum": {
                        "$convert": {
                            "input": {"$ifNull": ["$actual_amount", "$amount"]},
                            "to": "double",
                            "onError": 0,
                            "onNull": 0,
                        }
                    }
                },
            }
        },
    ]

    this_week_values = [0.0] * 7
    last_week_values = [0.0] * 7

    for row in collection.aggregate(pipeline):
        period = row.get("_id", {}).get("period")
        day = int(row.get("_id", {}).get("day", 0))
        revenue = float(row.get("revenue", 0.0))

        if day < 1 or day > 7:
            continue

        index = day - 1
        if period == "this_week":
            this_week_values[index] = revenue
        elif period == "last_week":
            last_week_values[index] = revenue

    subtitle = (
        "Revenue by day | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return DailyRevenueSlideData(
        subtitle=subtitle,
        categories=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_fourth_slide_disco_distribution(
    collection: Collection,
    payment_method: str | None = None,
) -> DiscoDistributionSlideData:
    completed_at_expr = _completed_at_expression()
    _, current_week_start, current_week_end = _get_week_bounds(
        collection,
        payment_method,
    )

    pipeline = [
        {
            "$match": _base_completed_match(payment_method)
        },
        {"$addFields": {"completed_at": completed_at_expr}},
        {
            "$match": {
                "completed_at": {
                    "$gte": current_week_start,
                    "$lt": current_week_end,
                }
            }
        },
        {
            "$project": {
                "disco": {
                    "$toUpper": {
                        "$trim": {
                            "input": {"$ifNull": ["$util", "UNKNOWN"]}
                        }
                    }
                }
            }
        },
        {
            "$group": {
                "_id": "$disco",
                "count": {"$sum": 1},
            }
        },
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
        "Transactions by disco (util) | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y}"
    )

    return DiscoDistributionSlideData(
        subtitle=subtitle,
        categories=categories,
        values=values,
    )


def build_fifth_slide_agent_performance(
    collection: Collection,
    top_n: int = 10,
    payment_method: str | None = None,
) -> AgentPerformanceSlideData:
    completed_at_expr = _completed_at_expression()
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(
        collection,
        payment_method,
    )

    pipeline = [
        {
            "$match": _base_completed_match(payment_method)
        },
        {"$addFields": {"completed_at": completed_at_expr}},
        {
            "$addFields": {
                "agent_key": {
                    "$trim": {
                        "input": {
                            "$toString": {
                                "$ifNull": [
                                    "$adept_account_number",
                                    {"$ifNull": ["$terminal_id", "$receiver"]},
                                ]
                            }
                        }
                    }
                }
            }
        },
        {
            "$match": {
                "completed_at": {
                    "$gte": previous_week_start,
                    "$lt": current_week_end,
                }
            }
        },
        {
            "$group": {
                "_id": "$agent_key",
                "this_week_transactions": {
                    "$sum": {
                        "$cond": [
                            {"$gte": ["$completed_at", current_week_start]},
                            1,
                            0,
                        ]
                    }
                },
                "last_week_transactions": {
                    "$sum": {
                        "$cond": [
                            {"$lt": ["$completed_at", current_week_start]},
                            1,
                            0,
                        ]
                    }
                },
                "this_week_revenue": {
                    "$sum": {
                        "$cond": [
                            {"$gte": ["$completed_at", current_week_start]},
                            {
                                "$convert": {
                                    "input": {"$ifNull": ["$actual_amount", "$amount"]},
                                    "to": "double",
                                    "onError": 0,
                                    "onNull": 0,
                                }
                            },
                            0,
                        ]
                    }
                },
                "last_week_revenue": {
                    "$sum": {
                        "$cond": [
                            {"$lt": ["$completed_at", current_week_start]},
                            {
                                "$convert": {
                                    "input": {"$ifNull": ["$actual_amount", "$amount"]},
                                    "to": "double",
                                    "onError": 0,
                                    "onNull": 0,
                                }
                            },
                            0,
                        ]
                    }
                },
            }
        },
        {"$match": {"_id": {"$ne": ""}}},
        {
            "$sort": {
                "this_week_revenue": -1,
                "this_week_transactions": -1,
                "_id": 1,
            }
        },
        {"$limit": top_n},
    ]

    rows: list[list[str | int]] = []
    for item in collection.aggregate(pipeline):
        rows.append(
            [
                str(item.get("_id", "N/A")),
                int(item.get("last_week_transactions", 0)),
                _format_currency_exact(float(item.get("last_week_revenue", 0.0))),
                int(item.get("this_week_transactions", 0)),
                _format_currency_exact(float(item.get("this_week_revenue", 0.0))),
            ]
        )

    if not rows:
        rows = [["N/A", 0, _format_currency_exact(0), 0, _format_currency_exact(0)]]

    subtitle = (
        "Top agents by TPV | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return AgentPerformanceSlideData(
        subtitle=subtitle,
        headers=[
            "Agent",
            "Last Week Txn",
            "Last Week Revenue",
            "This Week Txn",
            "This Week Revenue",
        ],
        rows=rows,
    )


def build_sixth_slide_user_usage_by_disco(
    collection: Collection,
    payment_method: str | None = None,
) -> UserUsageByDiscoSlideData:
    completed_at_expr = _completed_at_expression()
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(
        collection,
        payment_method,
    )

    pipeline = [
        {
            "$match": _base_completed_match(payment_method)
        },
        {"$addFields": {"completed_at": completed_at_expr}},
        {
            "$match": {
                "completed_at": {
                    "$gte": previous_week_start,
                    "$lt": current_week_end,
                }
            }
        },
        {
            "$project": {
                "period": {
                    "$cond": [
                        {"$gte": ["$completed_at", current_week_start]},
                        "this_week",
                        "last_week",
                    ]
                },
                "disco": {
                    "$toUpper": {
                        "$trim": {
                            "input": {"$ifNull": ["$util", "UNKNOWN"]}
                        }
                    }
                },
                "user_key": {
                    "$trim": {
                        "input": {
                            "$toString": {
                                "$ifNull": ["$meter_number", "$receiver"]
                            }
                        }
                    }
                },
            }
        },
        {
            "$match": {
                "disco": {"$ne": ""},
                "user_key": {"$ne": ""},
            }
        },
        {
            "$group": {
                "_id": {
                    "period": "$period",
                    "disco": "$disco",
                },
                "users": {"$addToSet": "$user_key"},
            }
        },
        {
            "$project": {
                "_id": 1,
                "count": {"$size": "$users"},
            }
        },
        {"$sort": {"_id.disco": 1}},
    ]

    disco_map: dict[str, dict[str, int]] = {}
    for row in collection.aggregate(pipeline):
        disco = str(row.get("_id", {}).get("disco", "UNKNOWN"))
        period = str(row.get("_id", {}).get("period", "last_week"))
        count = int(row.get("count", 0))
        if disco not in disco_map:
            disco_map[disco] = {"last_week": 0, "this_week": 0}
        disco_map[disco][period] = count

    categories = sorted(disco_map.keys())
    if not categories:
        categories = ["NO DATA"]
        last_week_values = [0]
        this_week_values = [0]
    else:
        last_week_values = [disco_map[disco]["last_week"] for disco in categories]
        this_week_values = [disco_map[disco]["this_week"] for disco in categories]

    subtitle = (
        "Unique users by disco | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return UserUsageByDiscoSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )


def build_seventh_slide_tpv_by_disco(
    collection: Collection,
    payment_method: str | None = None,
) -> TPVByDiscoSlideData:
    completed_at_expr = _completed_at_expression()
    previous_week_start, current_week_start, current_week_end = _get_week_bounds(
        collection,
        payment_method,
    )

    pipeline = [
        {
            "$match": _base_completed_match(payment_method)
        },
        {"$addFields": {"completed_at": completed_at_expr}},
        {
            "$match": {
                "completed_at": {
                    "$gte": previous_week_start,
                    "$lt": current_week_end,
                }
            }
        },
        {
            "$project": {
                "period": {
                    "$cond": [
                        {"$gte": ["$completed_at", current_week_start]},
                        "this_week",
                        "last_week",
                    ]
                },
                "disco": {
                    "$toUpper": {
                        "$trim": {
                            "input": {"$ifNull": ["$util", "UNKNOWN"]}
                        }
                    }
                },
                "amount": {
                    "$convert": {
                        "input": {"$ifNull": ["$actual_amount", "$amount"]},
                        "to": "double",
                        "onError": 0,
                        "onNull": 0,
                    }
                },
            }
        },
        {"$match": {"disco": {"$ne": ""}}},
        {
            "$group": {
                "_id": {
                    "period": "$period",
                    "disco": "$disco",
                },
                "tpv": {"$sum": "$amount"},
            }
        },
    ]

    disco_map: dict[str, dict[str, float]] = {}
    for row in collection.aggregate(pipeline):
        disco = str(row.get("_id", {}).get("disco", "UNKNOWN"))
        period = str(row.get("_id", {}).get("period", "last_week"))
        tpv = float(row.get("tpv", 0.0))
        if disco not in disco_map:
            disco_map[disco] = {"last_week": 0.0, "this_week": 0.0}
        disco_map[disco][period] = tpv

    categories = sorted(
        disco_map.keys(),
        key=lambda disco: disco_map[disco]["this_week"],
        reverse=True,
    )

    if not categories:
        categories = ["NO DATA"]
        last_week_values = [0.0]
        this_week_values = [0.0]
    else:
        last_week_values = [disco_map[disco]["last_week"] for disco in categories]
        this_week_values = [disco_map[disco]["this_week"] for disco in categories]

    subtitle = (
        "TPV by disco | "
        f"{current_week_start:%d %b %Y} to {(current_week_end - timedelta(seconds=1)):%d %b %Y} "
        "vs previous week"
    )

    return TPVByDiscoSlideData(
        subtitle=subtitle,
        categories=categories,
        last_week_values=last_week_values,
        this_week_values=this_week_values,
    )
