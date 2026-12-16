import copy
from typing import Dict, Any


POSTGRES_QUERIES = {
    "bank_transfers": """
        SELECT COUNT(amount) AS count, COALESCE(SUM(amount), 0) AS total
        FROM public.wallet_ledger
        WHERE charge_type = 'bank_transfer'
          AND "timestamp" >= $1
          AND "timestamp" < $2
    """,
    "wallet_funding": """
        SELECT COUNT(amount) AS count, COALESCE(SUM(amount), 0) AS total
        FROM public.wallet_ledger
        WHERE category = 'Credit'
          AND charge_type = 'Wallet_Funding'
          AND "timestamp" >= $1
          AND "timestamp" < $2
    """,
    "reversals": """
        SELECT COUNT(amount) AS count, COALESCE(SUM(amount), 0) AS total
        FROM public.wallet_ledger
        WHERE category = 'Credit'
          AND payment_reference ILIKE '%RV%'
          AND "timestamp" >= $1
          AND "timestamp" < $2
    """,
}

MONGO_PIPELINES = {
    "service_summary": [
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
    "util_summary": [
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
        {"$limit": 10},
    ],
    "top_merchants": [
        {
            "$match": {
                "status": "fulfilled",
                "merchant_id": {"$ne": None},
                "date_completed": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$merchant_id",
                "business_name": {"$first": "$business_name"},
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
                "merchant_id": "$_id",
                "business_name": 1,
                "totalAmount": 1,
                "totalCommission": 1,
                "count": 1,
            }
        },
        {"$sort": {"totalCommission": -1}},
        {"$limit": 5},
    ],
    "daily_transaction_summary": [
        {
            "$match": {"date_completed": {"$gte": "{{start}}", "$lt": "{{end}}"}}
        },
        {
            "$project": {
                "status": 1,
                "day": {"$substr": ["$date_completed", 0, 10]},
            }
        },
        {
            "$group": {
                "_id": "$day",
                "total_failed": {"$sum": {"$cond": [{"$eq": ["$status", "failed"]}, 1, 0]}},
                "total_fulfilled": {"$sum": {"$cond": [{"$eq": ["$status", "fulfilled"]}, 1, 0]}},
                "total_transactions": {"$sum": 1},
            }
        },
        {
            "$project": {
                "_id": 0,
                "day": "$_id",
                "total_failed": 1,
                "total_fulfilled": 1,
                "total_transactions": 1,
            }
        },
    ],
}


def get_postgres_queries() -> Dict[str, str]:
    return copy.deepcopy(POSTGRES_QUERIES)


def get_mongo_pipeline(name: str, start: str, end: str) -> list[Dict[str, Any]]:
    if name not in MONGO_PIPELINES:
        available = ", ".join(sorted(MONGO_PIPELINES.keys()))
        raise ValueError(f"Unknown mongo pipeline '{name}'. Available: {available}")

    pipeline = copy.deepcopy(MONGO_PIPELINES[name])
    match_stage = pipeline[0].get("$match", {})
    if "date_completed" in match_stage:
        match_stage["date_completed"] = {"$gte": start, "$lt": end}
    return pipeline
