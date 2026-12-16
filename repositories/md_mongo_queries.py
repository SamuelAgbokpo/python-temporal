import copy
from datetime import datetime
from typing import Any, Dict


MD_MONGO_PIPELINES = {
    "sales_by_channel": [
        {
            "$match": {
                "status": "fulfilled",
                "createdAt": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$platform",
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
    "sales_by_payment_method": [
        {
            "$match": {
                "status": "fulfilled",
                "createdAt": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": {
                    "payment_method": "$payment_method"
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
                "count": {
                    "$sum": 1
                }
            }
        },
        {
            "$group": {
                "_id": "$_id.payment_method",
                "totalAmount": {
                    "$sum": "$totalAmount"
                },
                "totalCommission": {
                    "$sum": "$totalCommission"
                },
                "count": {
                    "$sum": "$count"
                }
            }
        },
        {
            "$project": {
                "_id": 0,
                "payment_method": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "count": 1
            }
        },
        {
            "$sort": {
                "totalCommission": -1
            }
        }
    ],
    "sales_by_user_category": [
        {
            "$match": {
                "status": "fulfilled",
                "createdAt": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": "$category",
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
                "transactionCount": {
                    "$sum": 1
                },
                "merchantCount": {
                    "$addToSet": "$merchant_id"
                },
                "userCount": {
                    "$addToSet": "$user_id"
                }
            }
        },
        {
            "$project": {
                "_id": 0,
                "category": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "transactionCount": 1,
                "merchantCount": {
                    "$size": "$merchantCount"
                },
                "userCount": {
                    "$size": "$userCount"
                }
            }
        },
        {
            "$sort": {
                "totalCommission": -1
            }
        }
    ],
    "sales_by_provider": [
        {
            "$match": {
                "status": "fulfilled",
                "createdAt": {"$gte": "{{start}}", "$lt": "{{end}}"},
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
                "count": {
                    "$sum": 1
                }
            }
        },
        {
            "$group": {
                "_id": "$_id.service",
                "totalAmount": {
                    "$sum": "$totalAmount"
                },
                "totalCommission": {
                    "$sum": "$totalCommission"
                },
                "count": {
                    "$sum": "$count"
                },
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
                "service": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "count": 1,
                "api_used": 1
            }
        },
        {
            "$sort": {
                "totalCommission": -1
            }
        }
    ],
    "total_sales": [
        {
            "$match": {
                "status": "fulfilled",
                "createdAt": {"$gte": "{{start}}", "$lt": "{{end}}"},
            }
        },
        {
            "$group": {
                "_id": None,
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
                "transactionCount": {
                    "$sum": 1
                }
            }
        },
        {
            "$project": {
                "_id": 0,
                "totalAmount": 1,
                "totalCommission": 1,
                "transactionCount": 1
            }
        }
    ],
}


def _format_date(value: str | datetime) -> Any:
    # Do not convert to string, pass datetime directly so PyMongo serializes as BSON Date
    return value


def get_md_mongo_pipeline(name: str, start: str | datetime, end: str | datetime) -> list[Dict[str, Any]]:
    from zoneinfo import ZoneInfo
    if name not in MD_MONGO_PIPELINES:
        available = ", ".join(sorted(MD_MONGO_PIPELINES.keys()))
        raise ValueError(f"Unknown MD mongo pipeline '{name}'. Available: {available}")

    # Ensure datetimes are timezone-aware so PyMongo converts them to UTC automatically
    tz = ZoneInfo("Africa/Lagos")
    if isinstance(start, datetime) and start.tzinfo is None:
        start = start.replace(tzinfo=tz)
    if isinstance(end, datetime) and end.tzinfo is None:
        end = end.replace(tzinfo=tz)

    pipeline = copy.deepcopy(MD_MONGO_PIPELINES[name])
    match_stage = pipeline[0].get("$match", {})
    if "createdAt" in match_stage:
        match_stage["createdAt"] = {
            "$gte": _format_date(start),
            "$lt": _format_date(end),
        }
    return pipeline
