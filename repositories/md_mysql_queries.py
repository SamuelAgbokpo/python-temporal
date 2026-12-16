import copy
import os
from typing import Dict


MD_MYSQL_QUERIES = {
    "collections_by_payment_method": """
        SELECT PaymentMethod, COUNT(*) AS count, SUM(amount_dispense) AS total
        FROM CardTransactions
        WHERE TransactionState = "completed"
		AND InitTime >= %s AND InitTime < %s
        GROUP BY PaymentMethod
    """,
    "total_collections": """
        SELECT  COUNT(*) AS count, COALESCE(SUM(amount_dispense),0) AS total
        FROM CardTransactions
        WHERE TransactionState = "completed"  
		AND InitTime >= %s AND InitTime < %s
    """,
}


def get_md_mysql_queries() -> Dict[str, str]:
    return copy.deepcopy(MD_MYSQL_QUERIES)
