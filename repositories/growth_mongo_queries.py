import copy
from datetime import datetime
from typing import Any, Dict


GROWTH_MONGO_PIPELINES = {
    "merchant_transaction_volume_by_platform": [
        {
            "$match": {
                "status": "fulfilled",
                "date_created": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$platform",
                "totalAmount": {
                    "$sum": {
                        "$convert": {
                            "input": "$amount",
                            "to": "double",
                            "onError": 0,
                            "onNull": 0,
                        }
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
                "transactionCount": {"$sum": 1},
                "merchantCount": {"$addToSet": "$merchant_id"},
                "userCount": {"$addToSet": "$user_id"},
            }
        },
        {
            "$project": {
                "_id": 0,
                "category": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "transactionCount": 1,
                "merchantCount": {"$size": "$merchantCount"},
                "userCount": {"$size": "$userCount"},
            }
        },
        {"$sort": {"totalCommission": -1}},
    ],
    "adept_generated_accounts": [
        {
            "$match": {
                "created_at": {"$gte": "{{start}}", "$lt": "{{end}}"}
            }
        },
        {
            "$group": {
                "_id": "$generated_by",
                "count": {"$sum": 1}
            }
        },
        {
            "$sort": {"count": -1}
        }
    ],
    "adept_active_accounts_by_service": [
        {
            "$match": {
                "status": "fulfilled",
                "payment_method": "adept",
                "date_created": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$service",
                "active_accounts": {"$addToSet": "$adept_account_number"}
            }
        },
        {
            "$project": {
                "_id": 0,
                "service": "$_id",
                "active_accounts": 1
            }
        }
    ],
    "adept_active_accounts_total": [
        {
            "$match": {
                "status": "fulfilled",
                "payment_method": "adept",
                "date_created": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": None,
                "active_accounts": {"$addToSet": "$adept_account_number"}
            }
        },
        {
            "$project": {
                "_id": 0,
                "active_accounts": 1
            }
        }
    ],
    "adept_volume_by_channel": [
        {
            "$match": {
                "status": "fulfilled",
                "payment_method": "adept",
                "date_created": {"$gte": "{{start}}", "$lt": "{{end}}"},
                "adept_account_number": {"$nin": [None, ""]},
            }
        },
        {
            "$group": {
                "_id": "$platform",
                "totalAmount": {
                    "$sum": {
                        "$convert": {
                            "input": "$amount",
                            "to": "double",
                            "onError": 0,
                            "onNull": 0,
                        }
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
                "transactionCount": {"$sum": 1},
            }
        },
        {
            "$project": {
                "_id": 0,
                "platform": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "transactionCount": 1,
            }
        },
        {"$sort": {"totalCommission": -1}}
    ],
    "adept_transactions_by_disco": [
        {
            "$match": {
                "status": "fulfilled",
                "payment_method": "adept",
                "date_created": {"$gte": "{{start}}", "$lt": "{{end}}"}
            }
        },
        {
            "$group": {
                "_id": {
                    "service": "$service",
                    "util": "$util"
                },
                "totalAmount": {
                    "$sum": {
                        "$convert": {
                            "input": "$amount",
                            "to": "double",
                            "onError": 0,
                            "onNull": 0
                        }
                    }
                },
                "totalCommission": {
                    "$sum": {
                        "$convert": {
                            "input": {
                                "$ifNull": ["$commission_amount", "0"]
                            },
                            "to": "double",
                            "onError": 0,
                            "onNull": 0
                        }
                    }
                },
                "count": {"$sum": 1}
            }
        },
        {
            "$group": {
                "_id": "$_id.service",
                "totalAmount": {"$sum": "$totalAmount"},
                "totalCommission": {"$sum": "$totalCommission"},
                "count": {"$sum": "$count"},
                "util": {
                    "$push": {
                        "util": "$_id.util",
                        "totalAmount": "$totalAmount",
                        "totalCommission": "$totalCommission",
                        "count": "$count"
                    }
                }
            }
        },
        {
            "$project": {
                "_id": 0,
                "payment_method": {"$literal": "adept"},
                "service": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "count": 1,
                "util": 1
            }
        },
        {"$sort": {"totalCommission": -1}}
    ],
    "adept_provider_performance": [
        {
            "$match": {
                "status": "fulfilled",
                "payment_method": "adept",
                "date_created": {"$gte": "{{start}}", "$lt": "{{end}}"}
            }
        },
        {
            "$group": {
                "_id": {
                    "service": "$service",
                    "api_used": "$api_used"
                },
                "totalAmount": {
                    "$sum": {
                        "$convert": {
                            "input": "$amount",
                            "to": "double",
                            "onError": 0,
                            "onNull": 0
                        }
                    }
                },
                "totalCommission": {
                    "$sum": {
                        "$convert": {
                            "input": {
                                "$ifNull": ["$commission_amount", "0"]
                            },
                            "to": "double",
                            "onError": 0,
                            "onNull": 0
                        }
                    }
                },
                "count": {"$sum": 1}
            }
        },
        {
            "$group": {
                "_id": "$_id.service",
                "totalAmount": {"$sum": "$totalAmount"},
                "totalCommission": {"$sum": "$totalCommission"},
                "count": {"$sum": "$count"},
                "api_used": {
                    "$push": {
                        "provider": "$_id.api_used",
                        "totalAmount": "$totalAmount",
                        "totalCommission": "$totalCommission",
                        "count": "$count"
                    }
                }
            }
        },
        {
            "$project": {
                "_id": 0,
                "payment_method": {"$literal": "adept"},
                "service": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "count": 1,
                "api_used": 1
            }
        },
        {"$sort": {"totalCommission": -1}}
    ],
    "cashier_remittance_summary": [
        {
            "$match": {
                "createdAt": {"$gte": "{{start}}", "$lt": "{{end}}"}
            }
        },
        {
            "$group": {
                "_id": "$payment_status",
                "count": {"$sum": 1},
                "total_remitted_sum": {
                    "$sum": {
                        "$convert": {
                            "input": "$total_remitted_amount",
                            "to": "double",
                            "onError": 0,
                            "onNull": 0
                        }
                    }
                },
                "total_expected_sum": {
                    "$sum": {
                        "$convert": {
                            "input": "$total_expected_amount",
                            "to": "double",
                            "onError": 0,
                            "onNull": 0
                        }
                    }
                }
            }
        },
        {
            "$project": {
                "_id": 0,
                "payment_status": "$_id",
                "count": 1,
                "total_remitted_sum": 1,
                "total_expected_sum": 1
            }
        },
        {
            "$sort": {
                "payment_status": 1
            }
        }
    ]
}


def _format_date(value: str | datetime) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return value


def get_growth_mongo_pipeline(name: str, start: str | datetime, end: str | datetime) -> list[Dict[str, Any]]:
    if name not in GROWTH_MONGO_PIPELINES:
        available = ", ".join(sorted(GROWTH_MONGO_PIPELINES.keys()))
        raise ValueError(f"Unknown growth mongo pipeline '{name}'. Available: {available}")

    pipeline = copy.deepcopy(GROWTH_MONGO_PIPELINES[name])
    match_stage = pipeline[0].get("$match", {})
    if "date_created" in match_stage:
        match_stage["date_created"] = {
            "$gte": _format_date(start),
            "$lt": _format_date(end),
        }
    if "created_at" in match_stage:
        # Convert start/end to datetime if they are not already
        dt_start = start if isinstance(start, datetime) else datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
        dt_end = end if isinstance(end, datetime) else datetime.strptime(end, "%Y-%m-%d %H:%M:%S")
        match_stage["created_at"] = {
            "$gte": dt_start,
            "$lt": dt_end,
        }
    if "createdAt" in match_stage:
        # Convert start/end to datetime if they are not already
        dt_start = start if isinstance(start, datetime) else datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
        dt_end = end if isinstance(end, datetime) else datetime.strptime(end, "%Y-%m-%d %H:%M:%S")
        match_stage["createdAt"] = {
            "$gte": dt_start,
            "$lt": dt_end,
        }
    return pipeline
