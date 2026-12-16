import copy
from datetime import datetime
from typing import Any, Dict


MONGO_PIPELINES = {
    "service_transaction_summary": [
        {
            "$match": {
                "status": "fulfilled",
                "date_completed": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$service",
                "totalAmount": {
                    "$sum": {
                        "$convert": {"input": "$amount", "to": "double", "onError": 0, "onNull": 0}
                    }
                },
                "totalCommission": {
                    "$sum": {
                        "$convert": {
                            "input": {"$ifNull": ["$commission_amount", "0"]},
                            "to": "double",
                            "onError": 0,
                            "onNull": 0,
                        }
                    }
                },
                "count": {"$sum": 1},
            }
        },
        {
            "$project": {
                "_id": 0,
                "service": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "count": 1,
            }
        },
    ],
    "active_merchants_weekly": [
        {
            "$match": {
                "status": "fulfilled",
                "date_completed": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$merchant_id",
                "merchant_code": {"$first": "$merchant_code"},
                "business_name": {"$first": "$business_name"},
                "totalAmount": {
                    "$sum": {
                        "$toDouble": "$amount"
                    }
                },
                "totalCommission": {
                    "$sum": {
                        "$toDouble": {"$ifNull": ["$commission_amount", "0"]}
                    }
                },
                "count": {"$sum": 1},
            }
        },
        {
            "$project": {
                "_id": 0,
                "merchant_id": "$_id",
                "merchant_code": 1,
                "business_name": 1,
                "totalAmount": 1,
                "totalCommission": 1,
                "count": 1,
            }
        },
        {"$sort": {"totalCommission": -1}},
    ],
    "weekly_status_counts": [
        {
            "$match": {
                "date_completed": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$status",
                "count": {"$sum": 1},
            }
        },
        {
            "$project": {
                "_id": 0,
                "status": "$_id",
                "count": 1,
            }
        },
    ],
    "daily_status_summary": [
        {
            "$match": {
                "date_completed": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": None,
                "total_failed": {
                    "$sum": {"$cond": [{"$eq": ["$status", "failed"]}, 1, 0]}
                },
                "total_inprogress": {
                    "$sum": {"$cond": [{"$eq": ["$status", "in-progress"]}, 1, 0]}
                },
                "total_fulfilled": {
                    "$sum": {"$cond": [{"$eq": ["$status", "fulfilled"]}, 1, 0]}
                },
                "total_transactions": {"$sum": 1},
            }
        },
        {
            "$project": {
                "_id": 0,
                "total_failed": 1,
                "total_inprogress": 1,
                "total_fulfilled": 1,
                "total_transactions": 1,
            }
        },
    ],
    "daily_service_status_summary": [
        {
            "$match": {
                "date_completed": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$service",
                "total_failed": {
                    "$sum": {"$cond": [{"$eq": ["$status", "failed"]}, 1, 0]}
                },
                "total_inprogress": {
                    "$sum": {"$cond": [{"$eq": ["$status", "in-progress"]}, 1, 0]}
                },
                "total_fulfilled": {
                    "$sum": {"$cond": [{"$eq": ["$status", "fulfilled"]}, 1, 0]}
                },
                "total_transactions": {"$sum": 1},
            }
        },
        {
            "$project": {
                "_id": 0,
                "service": "$_id",
                "total_failed": 1,
                "total_inprogress": 1,
                "total_fulfilled": 1,
                "total_transactions": 1,
            }
        },
        {"$sort": {"total_transactions": -1}},
    ],
    "util_performance_summary": [
        {
            "$match": {
                "status": "fulfilled",
                "date_completed": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$util",
                "totalAmount": {
                    "$sum": {
                        "$convert": {"input": "$amount", "to": "double", "onError": 0, "onNull": 0}
                    }
                },
                "totalCommission": {
                    "$sum": {
                        "$convert": {
                            "input": {"$ifNull": ["$commission_amount", "0"]},
                            "to": "double",
                            "onError": 0,
                            "onNull": 0,
                        }
                    }
                },
                "count": {"$sum": 1},
            }
        },
        {
            "$project": {
                "_id": 0,
                "util": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "count": 1,
            }
        },
        {"$sort": {"totalAmount": -1}},
    ],
}


def _format_date(value: str | datetime) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return value


def get_mongo_pipeline(name: str, start: str | datetime, end: str | datetime) -> list[Dict[str, Any]]:
    if name not in MONGO_PIPELINES:
        available = ", ".join(sorted(MONGO_PIPELINES.keys()))
        raise ValueError(f"Unknown mongo pipeline '{name}'. Available: {available}")

    pipeline = copy.deepcopy(MONGO_PIPELINES[name])
    match_stage = pipeline[0].get("$match", {})
    if "date_completed" in match_stage:
        match_stage["date_completed"] = {
            "$gte": _format_date(start),
            "$lt": _format_date(end),
        }
    return pipeline
