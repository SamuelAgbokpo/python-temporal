# common/eligibility.py
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional


def extra_query_for_collection(
    collection: str,
    *,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    SINGLE SOURCE OF TRUTH for eligibility filters.

    bill_payment_transaction_items eligibility:
      - status in {fulfilled, failed}
      - OR status=pending AND createdAt < (now_utc - 24h)

    IMPORTANT:
      - pending aging uses createdAt (NOT updatedAt).
      - returns a Mongo query fragment (dict).
    """
    c = (collection or "").strip()

    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    # Mongo stores naive datetimes in many setups, so we compare with naive
    pending_cutoff_naive = (now_utc - timedelta(hours=24)).replace(tzinfo=None)

    if c == "bill_payment_transaction_items":
        return {
            "$or": [
                {"status": {"$in": ["fulfilled", "failed"]}},
                {"status": "pending", "createdAt": {"$lt": pending_cutoff_naive}},
            ]
        }

    return {}
