import copy
import os
from typing import Dict

MYSQL_GROWTH_QUERIES = {
    "merchant_wallet_mappings": """
        SELECT DISTINCT mu.merchant_id, mu.user_id, mu.wallet_id, mu.user_category
        FROM __USER_MGT_SCHEMA__.`merchant_users` mu
        JOIN __USER_MGT_SCHEMA__.`merchant_profiles` mp ON mu.merchant_id = mp.merchant_id
        WHERE mu.wallet_id IS NOT NULL
    """,
    "user_wallet_mappings": """
        SELECT DISTINCT id, username, wallet_id, user_type
        FROM __USER_MGT_SCHEMA__.`contoso_users`
        WHERE wallet_id IS NOT NULL
    """,
    "merchant_login_count": """
        SELECT COUNT(DISTINCT u.id) AS login_count
        FROM __USER_MGT_SCHEMA__.`users` u
        JOIN __USER_MGT_SCHEMA__.`merchant_users` mu ON u.id = mu.user_id
        WHERE u.last_login >= %s AND u.last_login < %s
    """,
}


def _mysql_identifier(value: str) -> str:
    return f"`{value.replace('`', '``')}`"


def get_growth_mysql_queries() -> Dict[str, str]:
    queries = copy.deepcopy(MYSQL_GROWTH_QUERIES)
    user_mgt_schema = (
        os.getenv("WEEKLY_REPORT_USER_MGT_SCHEMA")
        or os.getenv("WEEKLY_REPORT_USER_MGT_MYSQL_DATABASE")
        or "user_mgt"
    ).strip()
    schema = _mysql_identifier(user_mgt_schema)
    for key in queries:
        queries[key] = queries[key].replace("__USER_MGT_SCHEMA__", schema)
    return queries
