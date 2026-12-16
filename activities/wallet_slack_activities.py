# from temporalio import activity
# import os
# from decimal import Decimal
# from typing import List, Tuple
# import psycopg2
# from dotenv import load_dotenv

# @activity.defn
# async def fetch_wallet_summary() -> List[Tuple[str, float, int]]:
#     conn = psycopg2.connect(
#         dbname=os.getenv("wallet_DB"),
#         user=os.getenv("DB_USER"),
#         password=os.getenv("DB_PASS"),
#         host=os.getenv("DB_HOST"),
#         port=os.getenv("DB_PORT", "5432")
#     )
#     cur = conn.cursor()
#     query = """
#         SELECT 
#             charge_type,
#             SUM(amount) AS total_amount,
#             COUNT(1) AS total_transactions
#         FROM 
#             wallet_ledger
#         WHERE 
#             timestamp >= NOW() - INTERVAL '30 minutes'
#             AND category = 'Credit'
#             AND payment_reference LIKE '%RV%'
#         GROUP BY 
#             charge_type

#         UNION ALL

#         SELECT
#             'TOTAL' AS charge_type,
#             SUM(amount),
#             COUNT(1)
#         FROM 
#             wallet_ledger
#         WHERE 
#             timestamp >= NOW() - INTERVAL '30 minutes'
#             AND category = 'Credit'
#             AND payment_reference LIKE '%RV%';
#     """
#     cur.execute(query)
#     raw_results = cur.fetchall()
#     cur.close()
#     conn.close()

#     # Convert Decimal to float
#     results = []
#     for charge_type, total_amount, count in raw_results:
#         results.append((charge_type, float(total_amount), count))

#     return results


# @activity.defn
# async def send_wallet_summary_to_slack(data: List[Tuple[str, float, int]]) -> None:
#     import requests

#     webhook = os.getenv("SLACK_WEBHOOK_URL")
#     if not webhook:
#         raise ValueError("Missing SLACK_WEBHOOK_URL in environment variables")

#     if not data:
#         message = "No RV credit transactions in the last 30 minutes."
#     else:
#         message = "*Wallet Reversal Summary (last 30 mins)*\n"
#         total_line = ""

#         for charge_type, amount, count in data:
#             if charge_type == "TOTAL":
#                 total_line = f"• TOTAL   → ₦{amount:,.2f} accross {count} txns\n"
#             else:
#                 message += f"• `{charge_type}` → ₦{amount:,.2f} across {count} txns\n"

#         message += total_line 

#     requests.post(webhook, json={"text": message})
from temporalio import activity
import os
from decimal import Decimal
from typing import List, Tuple
import psycopg2
from dotenv import load_dotenv

@activity.defn
async def fetch_wallet_summary() -> List[Tuple[str, float, int]]:
    conn = psycopg2.connect(
        dbname=os.getenv("wallet_DB"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASS"),
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT", "5432")
    )
    cur = conn.cursor()
    query = """
        SELECT 
            charge_type,
            COALESCE(SUM(amount), 0) AS total_amount,
            COUNT(1) AS total_transactions
        FROM 
            wallet_ledger
        WHERE 
            timestamp >= NOW() - INTERVAL '30 minutes'
            AND category = 'Credit'
            AND payment_reference LIKE '%RV%'
        GROUP BY 
            charge_type

        UNION ALL

        SELECT
            'TOTAL' AS charge_type,
            COALESCE(SUM(amount), 0),
            COUNT(1)
        FROM 
            wallet_ledger
        WHERE 
            timestamp >= NOW() - INTERVAL '30 minutes'
            AND category = 'Credit'
            AND payment_reference LIKE '%RV%';
    """
    cur.execute(query)
    raw_results = cur.fetchall()
    cur.close()
    conn.close()

    # Convert Decimal to float
    results = []
    for charge_type, total_amount, count in raw_results:
        results.append((charge_type, float(total_amount), count))

    return results


@activity.defn
async def send_wallet_summary_to_slack(data: List[Tuple[str, float, int]]) -> None:
    import requests

    webhook = os.getenv("SLACK_WEBHOOK_URL")
    if not webhook:
        raise ValueError("Missing SLACK_WEBHOOK_URL in environment variables")

    if not data:
        message = "No RV credit transactions in the last 30 minutes."
    else:
        message = "*Wallet Reversal Summary (last 30 mins)*\n"
        total_line = ""

        for charge_type, amount, count in data:
            if charge_type == "TOTAL":
                total_line = f"• TOTAL   → ₦{amount:,.2f} accross {count} txns\n"
            else:
                message += f"• `{charge_type}` → ₦{amount:,.2f} across {count} txns\n"

        message += total_line 

    requests.post(webhook, json={"text": message})

