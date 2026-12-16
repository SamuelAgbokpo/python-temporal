from datetime import timedelta
from typing import Any, Dict
from temporalio import workflow


@workflow.defn(name="AppReviewsScraper")
class AppReviewsWorkflow:
    """
    Workflow that fetches new reviews from iOS App Store and Google Play Store
    for a list of monitored apps configured in .env and posts notifications to Slack.
    """

    @workflow.run
    async def run(self) -> Dict[str, Any]:
        workflow.logger.info("AppReviewsWorkflow started.")

        # 1. Fetch the list of monitored apps from configuration (.env)
        apps = await workflow.execute_activity(
            "get_monitored_apps",
            start_to_close_timeout=timedelta(minutes=5),
        )

        if not apps:
            workflow.logger.info("No monitored apps found in configuration.")
            return {"status": "success", "apps_processed": 0, "total_posted_reviews": 0}

        workflow.logger.info(f"Processing {len(apps)} app(s)...")

        total_posted = 0
        for app in apps:
            app_name = app.get("app_name", "Unknown")
            workflow.logger.info(f"⏳ Scheduling scraper activity for app: {app_name}")
            
            # Execute scraper activity for this app
            posted = await workflow.execute_activity(
                "fetch_and_post_new_reviews",
                args=[app],
                start_to_close_timeout=timedelta(minutes=15),
            )
            
            workflow.logger.info(f"✅ Scraper activity completed for {app_name}. Posted {posted} new review(s).")
            total_posted += posted

        return {
            "status": "success",
            "apps_processed": len(apps),
            "total_posted_reviews": total_posted
        }
