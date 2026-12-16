from __future__ import annotations

import os
import logging
import httpx
from temporalio import activity

from services.app_reviews_service import (
    fetch_apple_reviews,
    fetch_google_reviews,
    is_review_posted_in_past_hours,
    format_grouped_slack_message
)

# Set up logging using Temporal's logger
logger = activity.logger if hasattr(activity, "logger") else logging.getLogger(__name__)


@activity.defn(name="fetch_and_post_new_reviews")
def fetch_and_post_new_reviews(app_config: dict) -> int:
    """
    Fetch reviews from iOS App Store and Google Play Store for a given app,
    filter to include iOS reviews posted in the past 48 hours and Android reviews posted
    in the past 12 hours, group them into a single Slack digest, and post it to Slack.
    
    This activity is completely stateless and has no external database dependencies.
    """
    app_name = app_config.get("app_name")
    apple_app_id = app_config.get("apple_app_id")
    apple_country = app_config.get("apple_country", "ng")
    google_package_id = app_config.get("google_package_id")
    google_country = app_config.get("google_country", "ng")
    
    if not app_name:
        raise ValueError("App name is required in app configuration.")

    slack_webhook_url = os.getenv("APP_REVIEWS_SLACK_WEBHOOK_URL")
    if not slack_webhook_url:
        logger.warning("fetch_and_post_new_reviews: Slack webhook URL is not configured. Skipping notifications.")
        return 0

    recent_reviews = []

    # 1. Fetch and filter Apple iOS reviews (24-hour lookback window for moderation propagation)
    if apple_app_id:
        try:
            ios_reviews = fetch_apple_reviews(app_name, apple_app_id, apple_country)
            for rev in ios_reviews:
                if is_review_posted_in_past_hours(rev["date"], hours=48):
                    recent_reviews.append(rev)
        except Exception as e:
            logger.error(f"Error fetching iOS reviews for {app_name}: {e}")

    # 2. Fetch and filter Android reviews (12-hour lookback window)
    if google_package_id:
        try:
            android_reviews = fetch_google_reviews(app_name, google_package_id, google_country)
            for rev in android_reviews:
                if is_review_posted_in_past_hours(rev["date"], hours=12):
                    recent_reviews.append(rev)
        except Exception as e:
            logger.error(f"Error fetching Android reviews for {app_name}: {e}")

    if not recent_reviews:
        logger.info(f"No recent reviews posted (iOS: 24h, Android: 12h) for {app_name}. Skipping Slack alert.")
        return 0

    # Sort the combined reviews chronologically (ascending) so they present in order of time
    recent_reviews.sort(key=lambda x: x["date"])
    
    logger.info(f"Grouping and posting {len(recent_reviews)} review(s) for {app_name}...")

    # Format into a single digest card
    payload = format_grouped_slack_message(app_name, recent_reviews)
    
    try:
        response = httpx.post(slack_webhook_url, json=payload, timeout=15.0)
        if response.status_code == 200:
            logger.info(f"Successfully posted daily reviews digest to Slack for {app_name}!")
            return len(recent_reviews)

        else:
            logger.error(f"Failed to post reviews digest to Slack for {app_name}. Status: {response.status_code}")
    except Exception as e:
        logger.error(f"Error sending grouped reviews Slack notification for {app_name}: {e}")

    return 0


@activity.defn(name="get_monitored_apps")
def get_monitored_apps() -> list[dict]:
    """
    Read MONITORED_APPS environment variable (JSON string) and parse it.
    """
    import json
    from dotenv import load_dotenv
    # Reload environment to pick up runtime updates in .env
    load_dotenv()
    apps_raw = os.getenv("MONITORED_APPS", "[]")
    try:
        return json.loads(apps_raw)
    except Exception as e:
        logger.error(f"Failed to parse MONITORED_APPS: {e}")
        return []
