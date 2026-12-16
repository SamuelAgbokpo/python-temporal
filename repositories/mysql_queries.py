import copy
import os
from typing import Dict


MYSQL_QUERIES = {
    "collections_summary": """
        SELECT COUNT(*) AS count, COALESCE(SUM(PaymentAmount), 0) AS total
        FROM PaymentAttempts
        WHERE PaymentStatus = 'payment_succesful'
          AND PaymentStartTime >= %s
          AND PaymentStartTime < %s
    """,
    "pending_payment_attempts": """
        SELECT COUNT(*) AS count, COALESCE(SUM(PaymentAmount), 0) AS total
        FROM PaymentAttempts
        WHERE PaymentStatus = 'payment_pending'
          AND PaymentStartTime >= %s
          AND PaymentStartTime < %s
    """,
    "list_of_all_approved_merchants": """
        SELECT DISTINCT
            m.id AS merchant_id,
            m.business_type,
            m.merchant_code,
            mbd.business_name,
            mc.official_email,
            mc.phone_number
        FROM __USER_MGT_SCHEMA__.`merchants` m
        LEFT JOIN __USER_MGT_SCHEMA__.`merchant_business_details` mbd
               ON m.id = mbd.merchant_id
        LEFT JOIN __USER_MGT_SCHEMA__.`merchant_contacts` mc
               ON m.id = mc.merchant_id
    """,
}


def _mysql_identifier(value: str) -> str:
    return f"`{value.replace('`', '``')}`"


def get_mysql_queries() -> Dict[str, str]:
    queries = copy.deepcopy(MYSQL_QUERIES)
    user_mgt_schema = (
        os.getenv("WEEKLY_REPORT_USER_MGT_SCHEMA")
        or os.getenv("WEEKLY_REPORT_USER_MGT_MYSQL_DATABASE")
        or "user_mgt"
    ).strip()
    schema = _mysql_identifier(user_mgt_schema)
    queries["list_of_all_approved_merchants"] = queries[
        "list_of_all_approved_merchants"
    ].replace("__USER_MGT_SCHEMA__", schema)
    return queries
