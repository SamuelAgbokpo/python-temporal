import logging
import os
from typing import List, Dict, Any
from pathlib import Path
from dotenv import load_dotenv
import aiohttp
from temporalio import activity

from clients.mongo_client import MongoClientManager

# Load environment variables
dotenv_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path)

# Configure logging
logger = logging.getLogger(__name__)

# MongoDB configuration
MONGO_PROVIDER_COLLECTION = os.getenv("MONGO_PROVIDER_COLLECTION", "providers")

SLACK_WEBHOOK_URL = os.getenv("PROVIDER_SLACK_URL")

if not SLACK_WEBHOOK_URL:
    logger.warning("PROVIDER_SLACK_URL not set in environment variables")

# Shared Mongo client manager (singleton, reused across activity runs) —
# same connection pattern as the other working Mongo activities.
_mongo_manager: MongoClientManager | None = None


def _get_provider_collection():
    global _mongo_manager
    if _mongo_manager is None:
        _mongo_manager = MongoClientManager.from_env(
            uri_env="MONGO_URI",
            database_env="MONGO_DB",
        )
    return _mongo_manager.get_database()[MONGO_PROVIDER_COLLECTION]

# Provider threshold mapping
# NOTE: Hard-coded thresholds are deprecated in favor of the `threshold_balance`
# field stored per-provider in the DB. Kept here (commented) for reference.
# PROVIDER_THRESHOLDS = {
#     "baxi": 20000000.00,
#     "capricorn": 20000000.00,
#     "ibedc": 25000000.00,
#     "easypay": 5000000.00,
#     "golad": 100000.00,
#     "prime": 100000.00,
#     "shago": 50000.00,
#     "celd": 1000000.00,
#     "accesspower": 1000000.00,
#     "kedco": 3000000.00,
#     "kaedco": 3000000.00,
#     "vtpass": 1000000.00,
#     "infobip": 300000.00,
#     "itex": 500000.00,
#     "startimes": 1000000.00,
#     "kano": 400000000.00,
#     "eedc": 5000000.00,
#     "jedc-cel": 1000000.00,
#     "acme": 5000000.00,
#     "bedc": 10000000.00,
#     "aba": 5000000.00,
#     "madobi": 1000000.00,
#     "buypower": 500000.00,
#     "xpresspay": 5000000.00,
#     "aedc-airvend": 5000000.00,
#     "africabeta": 1000000.00,
#     "jedc-aes": 1000000.00,
# }


@activity.defn(name="fetch_provider_balances")
def fetch_provider_balances() -> List[Dict[str, Any]]:
    """Fetch provider balances from the MongoDB `provider` collection.

    Defined as a sync activity: pymongo blocks, so this must run on the
    worker's activity_executor thread pool rather than its event loop.
    """
    try:
        collection = _get_provider_collection()

        cursor = collection.find(
            {},
            {
                "_id": 0,
                "name": 1,
                "balance": 1,
                "threshold_balance": 1,
                "account_name": 1,
                "account_number": 1,
                "bank_name": 1,
            },
        )
        balances = [
            {
                "provider": doc.get("name"),
                "balance": doc.get("balance"),
                "threshold_balance": doc.get("threshold_balance"),
                "account_name": doc.get("account_name"),
                "account_number": doc.get("account_number"),
                "bank_name": doc.get("bank_name"),
            }
            for doc in cursor
        ]

        if not balances:
            logger.warning(
                f"No documents found in collection: {MONGO_PROVIDER_COLLECTION}"
            )
            return []

        logger.info(f"Fetched {len(balances)} provider balances from MongoDB")
        return balances

    except Exception as e:
        logger.error(f"Error fetching balances from MongoDB: {e}")
        raise


@activity.defn(name="check_balance_thresholds")
async def check_balance_thresholds(
    balances: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Check which providers have balances below their thresholds."""
    alerts: List[Dict[str, Any]] = []

    for provider_data in balances:
        provider = str(provider_data.get("provider", "")).lower()
        balance_raw = provider_data.get("balance")

        if not provider:
            continue

        # 🔍 Debug log to catch bad data early
        logger.debug(
            "Processing provider=%s balance=%s type=%s",
            provider,
            balance_raw,
            type(balance_raw),
        )

        try:
            # ✅ SAFE balance normalization -> always a float
            if balance_raw is None:
                continue

            elif isinstance(balance_raw, bool):
                # guard against bool being treated as a number
                logger.error(
                    f"Unsupported balance type for {provider}: {balance_raw}"
                )
                continue

            elif isinstance(balance_raw, (int, float)):
                balance = float(balance_raw)

            elif isinstance(balance_raw, str):
                balance_clean = (
                    balance_raw
                    .replace("₦", "")
                    .replace("N ", "")
                    .replace(",", "")
                    .strip()
                )
                if balance_clean in {"", "N/A", "undefined", "-"}:
                    continue

                balance = float(balance_clean)

            else:
                logger.error(
                    f"Unsupported balance type for {provider}: {balance_raw}"
                )
                continue

            # Use the per-provider threshold stored in the DB (`threshold_balance`)
            threshold_raw = provider_data.get("threshold_balance")
            if threshold_raw is None:
                logger.debug(f"No threshold defined for provider: {provider}")
                continue

            try:
                threshold = float(threshold_raw)
            except (TypeError, ValueError):
                logger.error(
                    f"Invalid threshold_balance for {provider}: {threshold_raw}"
                )
                continue

            if balance < threshold:
                alerts.append(
                    {
                        "provider": provider,
                        "current_balance": balance,
                        "threshold": threshold,
                        "account_name": provider_data.get("account_name", "N/A"),
                        "account_number": provider_data.get("account_number", "N/A"),
                        "bank_name": provider_data.get("bank_name", "N/A"),
                    }
                )

                logger.warning(
                    "Alert: %s balance (₦%s) below threshold (₦%s)",
                    provider,
                    f"{balance:,.2f}",
                    f"{threshold:,.2f}",
                )

        except Exception as e:
            logger.error(
                f"Failed processing balance for provider={provider}: {e}"
            )
            continue

    logger.info(f"Generated {len(alerts)} alerts")
    return alerts


@activity.defn(name="send_slack_alerts")
async def send_slack_alerts(alerts: List[Dict[str, Any]]) -> None:
    """Send alerts to Slack channel."""
    if not alerts:
        logger.info("No alerts to send")
        return

    try:
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"⚠️ Low Provider Balance Alert: {len(alerts)} "
                            f"{'provider' if len(alerts) == 1 else 'providers'} below threshold",
                },
            }
        ]

        for alert in alerts:
            blocks.extend(
                [
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": (
                                f"*{alert['provider'].upper()}*\n"
                                f"Current Balance: ₦{alert['current_balance']:,.2f}\n"
                                f"Threshold: ₦{alert['threshold']:,.2f}"
                            ),
                        },
                    },
                    {"type": "divider"},
                ]
            )

        payload = {
            "blocks": blocks,
            "text": f"Low Provider Balance Alert: {len(alerts)} providers below threshold",
        }

        async with aiohttp.ClientSession() as session:
            async with session.post(SLACK_WEBHOOK_URL, json=payload) as response:
                if response.status != 200:
                    raise RuntimeError(
                        f"Slack webhook failed with status {response.status}"
                    )

        logger.info(f"Successfully sent {len(alerts)} alerts to Slack")

    except Exception as e:
        logger.error(f"Error sending Slack alerts: {e}")
        raise

