import logging
import os
from typing import Any, Dict, Optional

import aiohttp
import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import RealDictCursor
from temporalio import activity

load_dotenv()
logger = logging.getLogger(__name__)

WALLET_DB_HOST = os.getenv("WALLET_DB_HOST")
WALLET_DB_USER = os.getenv("WALLET_DB_USER")
WALLET_DB_PASS = os.getenv("WALLET_DB_PASS")
WALLET_DB_NAME = os.getenv("WALLET_DB_NAME")
WALLET_DB_PORT = os.getenv("WALLET_DB_PORT", "5432")
WALLET_TABLE = os.getenv("WALLET_TABLE", "wallet")
ONEUBANK_WALLET_ID = os.getenv("ONEUBANK_WALLET_ID", "497")
ONEUBANK_BALANCE_THRESHOLD = 100_000.00
# Reuse the ACME destination by default so this alert reaches the same Pager app.
ONEUBANK_SLACK_WEBHOOK_URL = os.getenv("ONEUBANK_SLACK_WEBHOOK_URL") or os.getenv(
    "ACME_SLACK_WEBHOOK_URL"
)


@activity.defn
async def fetch_oneubank_wallet_balance() -> Optional[Dict[str, Any]]:
    """Fetch the 1UBank wallet by its database ID."""
    conn = None
    try:
        conn = psycopg2.connect(
            host=WALLET_DB_HOST,
            user=WALLET_DB_USER,
            password=WALLET_DB_PASS,
            dbname=WALLET_DB_NAME,
            port=WALLET_DB_PORT,
        )
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""SELECT id, title, business_id, user_id, balance, datecreated,
                          lastmodified, category, type, is_active
                   FROM {WALLET_TABLE} WHERE id = %s""",
                (int(ONEUBANK_WALLET_ID),),
            )
            result = cur.fetchone()
        if not result:
            logger.warning("No 1UBank wallet found with id %s", ONEUBANK_WALLET_ID)
            return None

        wallet = dict(result)
        for field in ("datecreated", "lastmodified"):
            if wallet.get(field) is not None:
                wallet[field] = wallet[field].isoformat()
        wallet["balance"] = float(wallet["balance"])
        return wallet
    except Exception:
        logger.exception("Failed fetching 1UBank wallet balance")
        raise
    finally:
        if conn is not None:
            conn.close()


@activity.defn
async def check_oneubank_balance_threshold(
    wallet_data: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not wallet_data:
        return None
    balance = float(wallet_data["balance"])
    if balance >= ONEUBANK_BALANCE_THRESHOLD:
        return None
    return {
        "wallet_id": wallet_data.get("id"),
        "user_id": wallet_data.get("user_id", "N/A"),
        "title": wallet_data.get("title", "N/A"),
        "business_id": wallet_data.get("business_id", "N/A"),
        "current_balance": balance,
        "threshold": ONEUBANK_BALANCE_THRESHOLD,
        "deficit": ONEUBANK_BALANCE_THRESHOLD - balance,
        "lastmodified": wallet_data.get("lastmodified", "N/A"),
    }


@activity.defn
async def send_oneubank_slack_alert(alert_data: Optional[Dict[str, Any]]) -> None:
    if not alert_data:
        return
    if not ONEUBANK_SLACK_WEBHOOK_URL:
        raise ValueError(
            "Set ONEUBANK_SLACK_WEBHOOK_URL or ACME_SLACK_WEBHOOK_URL for the Pager app destination"
        )

    current = alert_data["current_balance"]
    threshold = alert_data["threshold"]
    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "⚠️ 1UBank Wallet Balance Alert"},
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*Provider:* 1UBank\n"
                    f"*Wallet Title:* {alert_data['title']}\n"
                    f"*Wallet ID:* {alert_data['wallet_id']}\n"
                    f"*User ID:* {alert_data['user_id']}\n"
                    f"*Business ID:* {alert_data['business_id']}\n"
                    f"*Current Balance:* ₦{current:,.2f}\n"
                    f"*Threshold:* ₦{threshold:,.2f}\n"
                    f"*Deficit:* ₦{alert_data['deficit']:,.2f}\n"
                    f"*Last Modified:* {alert_data['lastmodified']}"
                ),
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "🔔 *Action Required:* Please fund the 1UBank wallet via CMS to avoid service disruption.",
            },
        },
    ]
    payload = {
        "blocks": blocks,
        "text": f"⚠️ 1UBank Wallet Balance Alert: ₦{current:,.2f} (below ₦{threshold:,.2f})",
    }
    async with aiohttp.ClientSession() as session:
        async with session.post(ONEUBANK_SLACK_WEBHOOK_URL, json=payload) as response:
            if response.status != 200:
                body = await response.text()
                raise RuntimeError(f"1UBank Slack webhook failed: {response.status} - {body}")
    logger.info("Successfully sent 1UBank wallet alert")
