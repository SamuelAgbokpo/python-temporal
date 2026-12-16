# import logging
# from datetime import timedelta
# from temporalio import workflow
# from temporalio.common import RetryPolicy

# # Configure logging
# logger = logging.getLogger(__name__)


# @workflow.defn
# class ProviderBalanceMonitorWorkflow:
#     """Temporal workflow for monitoring provider balances."""
    
#     @workflow.run
#     async def run(self) -> str:
      
#         """Main workflow execution."""
#         try:
#             # Fetch balances from Redis
#             balances = await workflow.execute_activity(
#                 # "fetch_provider_balances",   # ✅ use string name
#                 start_to_close_timeout=timedelta(minutes=2),
#                 retry_policy=RetryPolicy(
#                     initial_interval=timedelta(seconds=1),
#                     maximum_interval=timedelta(seconds=10),
#                     maximum_attempts=3,
#                 ),
#             )
            
#             # Check thresholds
#             alerts = await workflow.execute_activity(
#                 "check_balance_thresholds",  # ✅ use string name
#                 balances,
#                 start_to_close_timeout=timedelta(minutes=1),
#                 retry_policy=RetryPolicy(
#                     initial_interval=timedelta(seconds=1),
#                     maximum_interval=timedelta(seconds=5),
#                     maximum_attempts=2,
#                 ),
#             )
            
#             # Send alerts if any
#             if alerts:
#                 await workflow.execute_activity(
#                     "send_slack_alerts",       # ✅ use string name
#                     alerts,
#                     start_to_close_timeout=timedelta(minutes=2),
#                     retry_policy=RetryPolicy(
#                         initial_interval=timedelta(seconds=2),
#                         maximum_interval=timedelta(seconds=10),
#                         maximum_attempts=3,
#                     ),
#                 )
#                 return f"Workflow completed: {len(alerts)} alerts sent"
#             else:
#                 return "Workflow completed: No alerts needed"
        
#         except Exception as e:
#             logger.error(f"Workflow error: {e}")
#             raise


# @workflow.defn
# class ProviderBalanceAlertWorkflow:
#     """Provider balance monitoring workflow that fits into the existing cron-based structure."""
    
#     @workflow.run
#     async def run(self) -> str:
#         """Run the provider balance monitoring workflow, fetching only the DB balance."""
#         try:
#             logger.info("Starting provider balance monitoring workflow")
            
#             # Fetch balances from Redis
#             balances = await workflow.execute_activity(
#                 "fetch_provider_balances",   # ✅ use string name
#                 start_to_close_timeout=timedelta(minutes=2),
#                 retry_policy=RetryPolicy(
#                     initial_interval=timedelta(seconds=1),
#                     maximum_interval=timedelta(seconds=10),
#                     maximum_attempts=3,
#                 ),
#             )
            
#             # Check thresholds
#             alerts = await workflow.execute_activity(
#                 "check_balance_thresholds",  # ✅ use string name
#                 balances,
#                 start_to_close_timeout=timedelta(minutes=1),
#                 retry_policy=RetryPolicy(
#                     initial_interval=timedelta(seconds=1),
#                     maximum_interval=timedelta(seconds=5),
#                     maximum_attempts=2,
#                 ),
#             )
            
#             # Send alerts if any
#             if alerts:
#                 await workflow.execute_activity(
#                     "send_slack_alerts",       # ✅ use string name
#                     alerts,
#                     start_to_close_timeout=timedelta(minutes=2),
#                     retry_policy=RetryPolicy(
#                         initial_interval=timedelta(seconds=2),
#                         maximum_interval=timedelta(seconds=10),
#                         maximum_attempts=3,
#                     ),
#                 )
#                 logger.info(f"Provider balance workflow completed: {len(alerts)} alerts sent")
#                 return f"Workflow completed: {len(alerts)} alerts sent"
#             else:
#                 logger.info("Provider balance workflow completed: No alerts needed")
#                 return "Workflow completed: No alerts needed"
        
#         except Exception as e:
#             logger.error(f"Provider balance workflow error: {e}")
#             raise