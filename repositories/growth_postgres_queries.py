import copy
from typing import Dict

POSTGRES_GROWTH_QUERIES = {
    "wallet_funding_by_wallet_id": """
        SELECT wallet_id, COUNT(*) AS count, SUM(amount) AS total
        FROM public.wallet_ledger
        WHERE charge_type = 'Wallet_Funding'
          AND category = 'Credit'
          AND "timestamp" >= %s
          AND "timestamp" < %s
        GROUP BY wallet_id;
    """,
}

def get_growth_postgres_queries() -> Dict[str, str]:
    return copy.deepcopy(POSTGRES_GROWTH_QUERIES)
