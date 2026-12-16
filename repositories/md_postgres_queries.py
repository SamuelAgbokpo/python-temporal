import copy
from typing import Dict


MD_POSTGRES_QUERIES: dict[str, str] = {
    "wallet_funding": """
        SELECT COUNT(*) AS count, COALESCE(SUM(amount), 0) AS total
        FROM public.wallet_ledger
        WHERE category = 'Credit'
          AND charge_type = 'Wallet_Funding'
          AND "timestamp" >= %s
          AND "timestamp" < %s
    """,
    "wallet_reversals": """
        SELECT COUNT(*) AS count, COALESCE(SUM(amount), 0) AS total
        FROM public.wallet_ledger
        WHERE category = 'Credit'
          AND payment_reference ILIKE '%%RV%%'
          AND "timestamp" >= %s
          AND "timestamp" < %s
    """,
    "total_wallet_balance": """
        SELECT COALESCE(SUM(balance), 0) AS total
        FROM public.wallet_ledger
    """,
}


def get_md_postgres_queries() -> Dict[str, str]:
    return copy.deepcopy(MD_POSTGRES_QUERIES)
