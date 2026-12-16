import os
import logging
from datetime import datetime, timedelta
from dotenv import load_dotenv

# Set up logging to stdout
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s - %(message)s")

# Load environment variables
load_dotenv()

from activities.app_reviews_activities import get_monitored_apps
from services.app_reviews_service import (
    fetch_apple_reviews,
    fetch_google_reviews,
    format_grouped_slack_message
)
import httpx

def main():
    print("Starting local Dry-Run test for Stateless Daily Reviews Scraper...")
    
    # 1. Load configuration
    apps = get_monitored_apps()
    print(f"Monitored apps loaded: {apps}")
    if not apps:
        print("Error: No monitored apps found in MONITORED_APPS env variable.")
        return

    slack_webhook_url = os.getenv("MD_SLACK_WEBHOOK_URL") or os.getenv("SLACK_WEBHOOK_URL")
    if not slack_webhook_url:
        print("Error: Slack webhook URL is not configured in .env.")
        return

    # 2. Process each app
    for app in apps:
        app_name = app.get("app_name")
        apple_app_id = app.get("apple_app_id")
        google_package_id = app.get("google_package_id")
        
        print(f"\n--- Processing reviews for {app_name} ---")
        
        all_reviews = []
        
        # In a real daily run, we check only 'yesterday'. 
        # For this dry-run verification, we will fetch reviews from the last 10 days
        # to ensure we capture actual data to post to Slack for verification.
        test_window_days = 10
        cutoff_date = datetime.utcnow() - timedelta(days=test_window_days)
        print(f"Dry-run: Filtering reviews posted after {cutoff_date.strftime('%Y-%m-%d %H:%M:%S')} UTC (last {test_window_days} days)")

        # Fetch iOS reviews
        if apple_app_id:
            try:
                ios_reviews = fetch_apple_reviews(app_name, apple_app_id, app.get("apple_country", "ng"))
                new_ios = [r for r in ios_reviews if r["date"] >= cutoff_date]
                print(f"iOS Store: Found {len(new_ios)} review(s) in test window.")
                all_reviews.extend(new_ios)
            except Exception as e:
                print(f"Error fetching iOS reviews: {e}")

        # Fetch Android reviews
        if google_package_id:
            try:
                android_reviews = fetch_google_reviews(app_name, google_package_id, app.get("google_country", "ng"))
                new_android = [r for r in android_reviews if r["date"] >= cutoff_date]
                print(f"Android Store: Found {len(new_android)} review(s) in test window.")
                all_reviews.extend(new_android)
            except Exception as e:
                print(f"Error fetching Android reviews: {e}")

        if not all_reviews:
            print(f"No reviews found in the last {test_window_days} days for {app_name}. Skipping Slack transmission.")
            continue

        # Sort chronologically
        all_reviews.sort(key=lambda x: x["date"])

        # Format into grouped Block Kit message
        print(f"Formatting grouped Slack card for {len(all_reviews)} review(s)...")
        payload = format_grouped_slack_message(app_name, all_reviews)
        
        # Send to Slack
        print("Sending Block Kit payload to Slack webhook...")
        try:
            response = httpx.post(slack_webhook_url, json=payload, timeout=15.0)
            print(f"Slack response status code: {response.status_code}")
            if response.status_code == 200:
                print("Slack transmission successful!")
            else:
                print(f"Slack transmission failed: {response.text}")
        except Exception as e:
            print(f"Failed to post to Slack: {e}")

if __name__ == "__main__":
    main()
