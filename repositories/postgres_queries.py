import copy
from typing import Dict


POSTGRES_QUERIES: dict[str, str] = {
    "bank_transfer_debits": """
        SELECT COUNT(*) AS count, COALESCE(SUM(amount), 0) AS total
        FROM public.wallet_ledger
        WHERE charge_type = 'bank_transfer'
          AND category = 'Debit'
          AND "timestamp" >= %s
          AND "timestamp" < %s
    """,
}


def get_postgres_queries() -> Dict[str, str]:
    return copy.deepcopy(POSTGRES_QUERIES)
