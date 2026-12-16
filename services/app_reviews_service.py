from __future__ import annotations

import os
import time
import logging
from datetime import datetime, timezone, timedelta
import httpx
import jwt
from googleapiclient.discovery import build
from google.oauth2 import service_account

logger = logging.getLogger(__name__)


def parse_apple_date(date_str: str) -> datetime:
    """
    Parse Apple ISO 8601 date string and convert it to naive UTC datetime.
    """
    if not date_str:
        return datetime.utcnow()
    try:
        # Standardize ISO 8601 formatting for backwards compatibility with python < 3.11
        if date_str.endswith("Z"):
            date_str = date_str[:-1] + "+00:00"
        dt = datetime.fromisoformat(date_str)
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    except Exception as e:
        logger.error(f"Failed to parse Apple date '{date_str}': {e}")
        return datetime.utcnow()


def parse_google_date(dt: datetime) -> datetime:
    """
    Ensure Google datetime is naive UTC.
    """
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def is_review_posted_in_past_hours(review_utc_dt: datetime, hours: int = 12) -> bool:
    """
    Check if the review was posted within the past N hours.
    """
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    return review_utc_dt >= cutoff


def fetch_apple_reviews(
    app_name: str,
    app_id: str,
    country: str = "ng"
) -> list[dict]:
    """
    Fetch reviews from Apple Store Connect API and convert to standard format.
    """
    logger.info(f"Fetching Apple reviews for app {app_name} (app_id: {app_id}) from official App Store Connect API")
    
    issuer_id = os.getenv("APP_STORE_ISSUER_ID")
    key_id = os.getenv("APP_STORE_KEY_ID")
    private_key_path = os.getenv("APP_STORE_PRIVATE_KEY_PATH", "auth_key.p8")
    private_key_content = os.getenv("APP_STORE_PRIVATE_KEY_CONTENT")
    
    if not issuer_id or not key_id:
        logger.error("Apple App Store Connect API configuration is missing (APP_STORE_ISSUER_ID, APP_STORE_KEY_ID)")
        return []
        
    private_key_pem = None
    if private_key_content:
        # Standardize escaped newlines from env configurations
        private_key_pem = private_key_content.replace("\\n", "\n")
    elif private_key_path and os.path.exists(private_key_path):
        try:
            with open(private_key_path, "r", encoding="utf-8") as f:
                private_key_pem = f.read()
        except Exception as e:
            logger.error(f"Failed to read Apple private key from path {private_key_path}: {e}")
            return []
            
    if not private_key_pem:
        logger.error("Apple private key PEM is missing or could not be loaded.")
        return []
        
    try:
        # Generate JWT token
        headers = {'kid': key_id, 'typ': 'JWT', 'alg': 'ES256'}
        now = int(time.time())
        payload = {
            'iss': issuer_id,
            'iat': now - 30,
            'exp': now + 1170,  # 20 minutes expiration
            'aud': 'appstoreconnect-v1'
        }
        token = jwt.encode(payload, private_key_pem, algorithm='ES256', headers=headers)

        
        # Fetch reviews from Apple App Store Connect API (max limit 50)
        url = f"https://api.appstoreconnect.apple.com/v1/apps/{app_id}/customerReviews"
        response = httpx.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            params={"limit": 50, "sort": "-createdDate"},
            timeout=15.0
        )
        
        if response.status_code != 200:
            logger.error(f"App Store Connect API failed for {app_name}: {response.status_code} - {response.text}")
            return []
            
        data = response.json().get('data', [])
        reviews = []
        for review in data:
            review_id = review.get("id")
            attrs = review.get("attributes", {})
            author = attrs.get("reviewerNickname", "Anonymous")
            rating = int(attrs.get("rating", 0))
            title = attrs.get("title", "")
            content = attrs.get("body", "")
            created_date_str = attrs.get("createdDate")
            
            review_date = parse_apple_date(created_date_str)
            app_link = f"https://apps.apple.com/app/id{app_id}"
            
            reviews.append({
                "id": review_id,
                "app_name": app_name,
                "platform": "iOS",
                "author": author,
                "rating": rating,
                "title": title,
                "content": content,
                "date": review_date,
                "app_link": app_link
            })
        return reviews
    except Exception as e:
        logger.error(f"Error fetching official Apple reviews for {app_name}: {e}")
        return []


def fetch_google_reviews(
    app_name: str,
    package_id: str,
    country: str = "ng",
    lang: str = "en",
    count: int = 50
) -> list[dict]:
    """
    Fetch reviews from Google Play Console Developer API and convert to standard format.
    """
    logger.info(f"Fetching Google Play reviews for app {app_name} (pkg: {package_id}) via Android Publisher API")
    
    json_key_path = os.getenv("GOOGLE_PLAY_API_JSON_PATH", "service_account.json")
    
    if not json_key_path or not os.path.exists(json_key_path):
        logger.error(f"Google Cloud Service Account JSON Key file is missing at path: {json_key_path}")
        return []
        
    try:
        creds = service_account.Credentials.from_service_account_file(
            json_key_path,
            scopes=['https://www.googleapis.com/auth/androidpublisher']
        )
        service = build('androidpublisher', 'v3', credentials=creds)
        
        result = service.reviews().list(
            packageName=package_id,
            maxResults=min(count, 100)
        ).execute()
        
        reviews = []
        for review in result.get('reviews', []):
            review_id = review.get('reviewId')
            author = review.get('authorName', 'Anonymous')
            comments = review.get('comments', [])
            if not comments:
                continue
            comment = comments[0].get('userComment', {})
            text = comment.get('text', '')
            rating = int(comment.get('starRating', 0))
            
            # Extract and parse lastModified seconds safely
            last_modified = comment.get('lastModified', {})
            seconds = int(last_modified.get('seconds', 0))
            review_date = datetime.fromtimestamp(seconds, tz=timezone.utc).replace(tzinfo=None)
            
            app_link = f"https://play.google.com/store/apps/details?id={package_id}"
            
            reviews.append({
                "id": review_id,
                "app_name": app_name,
                "platform": "Android",
                "author": author,
                "rating": rating,
                "title": "",
                "content": text,
                "date": review_date,
                "app_link": app_link
            })
        return reviews
    except Exception as e:
        logger.error(f"Error fetching Google Play reviews via Developer API for {app_name}: {e}")
        return []


def format_grouped_slack_message(app_name: str, reviews: list[dict]) -> dict:
    """
    Format a list of reviews for a specific app into a single grouped Slack Block Kit message.
    """
    if not reviews:
        return {}

    ios_count = sum(1 for r in reviews if r["platform"] == "iOS")
    android_count = sum(1 for r in reviews if r["platform"] == "Android")
    
    fallback_text = f"📋 {app_name} - Reviews Digest: {len(reviews)} review(s) received."
    
    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"📋 Reviews Digest | {app_name}",
                "emoji": True
            }
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Recent Reviews Summary:*\n• *Total:* `{len(reviews)}` review(s)\n• 🍏 *iOS (past 48h):* `{ios_count}` | 🤖 *Android (past 12h):* `{android_count}`"
            }
        },
        {
            "type": "divider"
        }
    ]

    # Limit to maximum 15 reviews in the card to avoid exceeding Slack's block limits (max 50 blocks)
    max_reviews_to_display = 15
    displayed_reviews = reviews[:max_reviews_to_display]
    
    for i, r in enumerate(displayed_reviews):
        platform_icon = "🍏[Apple Store]" if r["platform"] == "iOS" else "🤖[Google playstore]"
        rating_stars = "⭐" * r["rating"]
        
        # Convert UTC review time to Lagos local time for presentation
        lagos_dt = r["date"] + timedelta(hours=1)
        date_str = lagos_dt.strftime("%Y-%m-%d %H:%M:%S")
        
        review_text = f"{platform_icon} *{r['author']}* | {rating_stars} | _Posted: {date_str} Lagos_\n"
        if r.get("title"):
            review_text += f"*Title:* _{r['title']}_\n"
        review_text += f"> \"{r['content']}\"\n"
        review_text += f"<{r['app_link']}|View on {r['platform']} Store 🔗>"
        
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": review_text
            }
        })
        
        # Append a small divider between items (except the last one)
        if i < len(displayed_reviews) - 1:
            blocks.append({"type": "divider"})

    # If some reviews were truncated, add a note
    if len(reviews) > max_reviews_to_display:
        truncated_count = len(reviews) - max_reviews_to_display
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"_...and {truncated_count} more review(s) were received. Open the stores to read all reviews._"
            }
        })

    return {
        "text": fallback_text,
        "blocks": blocks
    }
