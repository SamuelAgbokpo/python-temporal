from motor.motor_asyncio import AsyncIOMotorClient
from temporalio import activity
import httpx
from dotenv import load_dotenv
import os
from datetime import datetime, timedelta

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI")
DB_NAME = os.getenv("DB_NAME")
COLLECTION_NAME = os.getenv("COLLECTION_NAME")
SLACK_WEBHOOK_URL = os.getenv("WEBHOOK_URL")



client = AsyncIOMotorClient(MONGO_URI)
db = client[DB_NAME]
collection = db[COLLECTION_NAME]

@activity.defn
async def check_prepaid_token():
    print("✅ Activity started")

    minutes_ago = datetime.utcnow() - timedelta(minutes=30)
    
    query = {
        "status": "fulfilled",
        "service": "power",
        "meter_type": "prepaid",
        "updatedAt": {"$gte": minutes_ago}
    }

    projection = {
        "transaction_id": 1,
        "token": 1,
        "util": 1
    }

    results = []
    cursor = collection.find(query, projection)

    def is_valid_token(token):
        if token is None:
            return False
        token = str(token).strip()
        return token and token.lower() != "n/a"

    async for tx in cursor:
        transaction_id = tx.get("transaction_id")
        token = tx.get("token")
        util = tx.get("util")

        if is_valid_token(token):
            msg = f"✅ Token is valid | Token: {token} | Transaction ID: {transaction_id} | Util: {util}"
            # results.append(msg)
            print(msg)
        else:
            msg = f"❌ Token is INVALID | Transaction ID: {transaction_id} | Util: {util}"
            results.append(msg)
            print(msg)
            slack_message = {
                "text": f"❌ Invalid token detected\n*Transaction ID:* `{transaction_id}`\n*Util:* `{util}`"
            }

            async with httpx.AsyncClient() as client:
                try:
                    await client.post(WEBHOOK_URL, json=slack_message)
                except Exception as e:
                    print(f"Error sending Slack message: {e}")
    return results