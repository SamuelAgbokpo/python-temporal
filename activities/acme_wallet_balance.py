import logging
import os
from typing import Optional, Dict, Any
from dotenv import load_dotenv
import psycopg2
from psycopg2.extras import RealDictCursor
import aiohttp
from temporalio import activity

# Load environment variables
load_dotenv()

# Configure logging
logger = logging.getLogger(__name__)

# Database Configuration
WALLET_DB_HOST = os.getenv("WALLET_DB_HOST")
WALLET_DB_USER = os.getenv("WALLET_DB_USER")
WALLET_DB_PASS = os.getenv("WALLET_DB_PASS")
WALLET_DB_NAME = os.getenv("WALLET_DB_NAME")
WALLET_DB_PORT = os.getenv("WALLET_DB_PORT", "5432")

# ACME Configuration - Using correct column name (id, not user_id)
ACME_WALLET_ID = os.getenv("ACME_WALLET_ID", "506")  # This queries the 'id' column
WALLET_TABLE = os.getenv("WALLET_TABLE", "wallet")

# Slack Configuration
ACME_SLACK_WEBHOOK_URL = os.getenv("ACME_SLACK_WEBHOOK_URL")

# Threshold Configuration (in the activity file like Alabi's approach)
ACME_BALANCE_THRESHOLD = 20000000.00  # 20M NGN


@activity.defn
async def fetch_acme_wallet_balance() -> Optional[Dict[str, Any]]:
    """
    Fetch ACME wallet balance from PostgreSQL database.
    Returns wallet balance information for wallet id 506.
    """
    try:
        logger.info(f"Fetching ACME wallet balance for wallet id: {ACME_WALLET_ID}")
        
        # Connect to PostgreSQL
        conn = psycopg2.connect(
            host=WALLET_DB_HOST,
            user=WALLET_DB_USER,
            password=WALLET_DB_PASS,
            dbname=WALLET_DB_NAME,
            port=WALLET_DB_PORT
        )
        
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Query to fetch wallet balance for ACME
        # Note: querying by 'id' column (integer), not 'user_id'
        query = f"""
            SELECT 
                id,
                title,
                business_id,
                user_id,
                balance,
                datecreated,
                lastmodified,
                category,
                type,
                is_active
            FROM {WALLET_TABLE}
            WHERE id = %s
        """
        
        cur.execute(query, (int(ACME_WALLET_ID),))
        result = cur.fetchone()
        
        cur.close()
        conn.close()
        
        if not result:
            logger.warning(f"No wallet found for id: {ACME_WALLET_ID}")
            return None
        
        # Convert to dict
        wallet_data = dict(result)
        
        # 👉 CORRECTION APPLIED HERE: Convert datetime objects to ISO 8601 strings
        # The psycopg2 RealDictCursor returns database timestamp/timestamptz columns
        # as Python datetime.datetime objects, which are not JSON serializable.
        if 'datecreated' in wallet_data and wallet_data['datecreated']:
            wallet_data['datecreated'] = wallet_data['datecreated'].isoformat()
        
        if 'lastmodified' in wallet_data and wallet_data['lastmodified']:
            wallet_data['lastmodified'] = wallet_data['lastmodified'].isoformat()
        
        # Handle balance conversion
        if 'balance' in wallet_data:
            wallet_data['balance'] = float(wallet_data['balance'])
        else:
            logger.error("Balance column not found in wallet table")
            raise ValueError("Balance column not found in wallet table")
        
        logger.info(f"ACME wallet balance fetched: ₦{wallet_data['balance']:,.2f}")
        logger.info(f"Wallet ID: {wallet_data.get('id')}")
        logger.info(f"Wallet Title: {wallet_data.get('title', 'N/A')}")
        logger.info(f"User ID: {wallet_data.get('user_id', 'N/A')}")
        logger.info(f"Last Modified: {wallet_data.get('lastmodified', 'N/A')}")
        
        return wallet_data # Now JSON-safe
    
    except psycopg2.Error as e:
        logger.error(f"Database error fetching ACME wallet balance: {e}")
        raise
    except Exception as e:
        logger.error(f"Unexpected error fetching ACME wallet balance: {e}")
        raise


@activity.defn
async def check_acme_balance_threshold(wallet_data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Check if ACME wallet balance is below the threshold.
    Returns alert data if balance is below threshold, None otherwise.
    """
    if not wallet_data:
        logger.warning("No wallet data provided for threshold check")
        return None
    
    try:
        balance = wallet_data.get('balance', 0)
        wallet_id = wallet_data.get('id')
        user_id = wallet_data.get('user_id')
        title = wallet_data.get('title', 'N/A')
        business_id = wallet_data.get('business_id', 'N/A')
        lastmodified = wallet_data.get('lastmodified', 'N/A')
        
        logger.info(f"Checking ACME balance: ₦{balance:,.2f} against threshold: ₦{ACME_BALANCE_THRESHOLD:,.2f}")
        
        # Check if balance is below threshold
        if balance < ACME_BALANCE_THRESHOLD:
            alert_data = {
                "wallet_id": wallet_id,
                "user_id": user_id,
                "title": title,
                "business_id": business_id,
                "current_balance": balance,
                "threshold": ACME_BALANCE_THRESHOLD,
                "deficit": ACME_BALANCE_THRESHOLD - balance,
                "lastmodified": lastmodified,
                "provider": "ACME"
            }
            logger.warning(f"⚠️ ACME wallet balance (₦{balance:,.2f}) is below threshold (₦{ACME_BALANCE_THRESHOLD:,.2f})")
            return alert_data
        else:
            logger.info(f"✅ ACME wallet balance is above threshold")
            return None
    
    except Exception as e:
        logger.error(f"Error checking ACME balance threshold: {e}")
        raise


@activity.defn
async def send_acme_slack_alert(alert_data: Optional[Dict[str, Any]]) -> None:
    """
    Send ACME wallet balance alert to Slack channel.
    """
    if not alert_data:
        logger.info("No alert data to send")
        return
    
    if not ACME_SLACK_WEBHOOK_URL:
        logger.error("ACME_SLACK_WEBHOOK_URL not set in environment variables")
        raise ValueError("ACME_SLACK_WEBHOOK_URL is required")
    
    try:
        current_balance = alert_data['current_balance']
        threshold = alert_data['threshold']
        deficit = alert_data['deficit']
        wallet_id = alert_data['wallet_id']
        user_id = alert_data.get('user_id', 'N/A')
        title = alert_data.get('title', 'N/A')
        business_id = alert_data.get('business_id', 'N/A')
        lastmodified = alert_data.get('lastmodified', 'N/A')
        
        # Prepare Slack message with blocks for better formatting
        message_blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "⚠️ ACME Wallet Balance Alert"
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Provider:* ACME (Contoso Wallet on Accelerate)\n"
                            f"*Wallet Title:* {title}\n"
                            f"*Wallet ID:* {wallet_id}\n"
                            f"*User ID:* {user_id}\n"
                            f"*Business ID:* {business_id}\n"
                            f"*Current Balance:* ₦{current_balance:,.2f}\n"
                            f"*Threshold:* ₦{threshold:,.2f}\n"
                            f"*Deficit:* ₦{deficit:,.2f}\n"
                            f"*Last Modified:* {lastmodified}"
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "🔔 *Action Required:* Please fund the ACME wallet via CMS to avoid service disruption."
                }
            }
        ]
        
        payload = {
            "blocks": message_blocks,
            "text": f"⚠️ ACME Wallet Balance Alert: ₦{current_balance:,.2f} (below ₦{threshold:,.2f})"
        }
        
        # Send to Slack
        async with aiohttp.ClientSession() as session:
            async with session.post(ACME_SLACK_WEBHOOK_URL, json=payload) as response:
                if response.status == 200:
                    logger.info(f"✅ Successfully sent ACME wallet alert to Slack")
                else:
                    error_text = await response.text()
                    logger.error(f"Failed to send ACME Slack alert: {response.status} - {error_text}")
                    raise Exception(f"Slack webhook returned status {response.status}")
    
    except Exception as e:
        logger.error(f"Error sending ACME Slack alert: {e}")
        raise