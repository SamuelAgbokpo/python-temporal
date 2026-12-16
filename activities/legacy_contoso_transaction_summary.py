# from temporalio import activity
# from dotenv import load_dotenv

# load_dotenv()


# @activity.defn
# async def query_transaction_summary_and_alert():
#     print("🚀 Activity started")

#     import aiomysql
#     import os
#     import requests

#     try:
#         print("⏳ Connecting to MySQL database...")

#         conn = await aiomysql.connect(
#             host=os.getenv("LDB_HOST"),
#             user=os.getenv("LDB_USER"),
#             password=os.getenv("LDB_PASS"),
#             db=os.getenv("LDB_NAME"),
#             port=int(os.getenv("LDB_PORT", 3306)),
#         )

#         print("✅ Connected to database.")

#         async with conn.cursor() as cur:
#             print("📊 Executing 30-minute transaction summary query...")

#             query = """
#                 SELECT
#                     service,
#                     api_used,
#                     COUNT(*) AS total_transactions,
#                     SUM(CASE WHEN status = 'Fulfilled' THEN 1 ELSE 0 END) AS total_success,
#                     SUM(CASE WHEN status = 'Failed' THEN 1 ELSE 0 END) AS total_failed,
#                     SUM(CASE WHEN status = 'Refunded' THEN 1 ELSE 0 END) AS total_refunded
#                 FROM power_transactionitems
#                 WHERE time_stamp >= NOW() - INTERVAL 30 MINUTE
#                 GROUP BY service, api_used
#                 ORDER BY service, api_used;
#             """

#             await cur.execute(query)
#             rows = await cur.fetchall()

#         conn.close()
#         print("✅ Query executed and DB connection closed.")
#         print(f"ℹ️ Rows returned: {len(rows)}")

#         # ------------------------------------------------------------------
#         # BUILD SLACK MESSAGE
#         # ------------------------------------------------------------------
#         # if not rows:
#         #     message = (
#         #         "*⚠️ No Transactions Found*\n"
#         #         "No Fulfilled, Failed, or Refunded transactions in the last 30 minutes."
#         #     )
#         # else:
#         #     message = "*🧾 30-Minute Transaction Summary*\n\n"

#         #     current_service = None

#         #     for row in rows:
#         #         service, api_used, status, total_tx, total_amount = row

#         #         # Detect new service group
#         #         if service != current_service:
#         #             # Add extra space between previous and new service groups
#         #             if current_service is not None:
#         #                 message += "\n"  # 👈 Blank line after finishing previous service

#         #         message += f"*👉 Service:* `{service}`\n"
#         #         current_service = service

#         #         # Add API details
#         #         message += (
#         #             f"• *API:* `{api_used}` — *{status}*\n"
#         #             f"  • Transactions: *{total_tx}*\n"
#         #             f"  • Total Amount: *{total_amount}*\n"
#         #             # "----------------------------------\n"
#         #         )

#         if not rows:
#             message = (
#                 "*⚠️ No Transactions Found*\n"
#                 "No transactions in the last 30 minutes."
#             )
#         else:
#             message = "*🧾 30-Minute Transaction Summary*\n\n"

#             current_service = None

#             for row in rows:
#                 (
#                 service,
#                 api_used,
#                 total_tx,
#                 total_success,
#                 total_failed,
#                 total_refunded
#                 ) = row

#                 # Compute success rate
#                 success_rate = round((total_success / total_tx) * 100, 2) if total_tx > 0 else 0

#                 # Detect new service group
#                 if service != current_service:
#                     if current_service is not None:
#                         message += "\n"  # Blank line between services
#                     message += f"*Service:* `{service}`\n"
#                     current_service = service

#                 # Add API summary (no more status split)
#                 message += (
#                     f"• *API:* `{api_used}`\n"
#                     f"  • Total Transactions: *{total_tx}*\n"
#                     f"  • Success: *{total_success}*\n"
#                     f"  • Failed: *{total_failed}*\n"
#                     f"  • Refunded: *{total_refunded}*\n"
#                     f"  • Success Rate: *{success_rate}%*\n"
#                     "----------------------------------\n"
#                 )
#         # ------------------------------------------------------------------
#         # SEND TO SLACK
#         # ------------------------------------------------------------------
#         slack_webhook_url = os.getenv("LSLACK_WEBHOOK_URL")

#         print("📨 Sending alert to Slack...")
#         response = requests.post(slack_webhook_url, json={"text": message})
#         print(f"🔎 Slack response code: {response.status_code}")

#         if response.status_code != 200:
#             print("❌ Slack error:", response.text)

#         print("✅ Slack alert sent successfully.")
#         return "Slack alert sent."

#     except Exception as e:
#         print("❌ Error during activity execution:", e)
#         raise

# from temporalio import activity
# from dotenv import load_dotenv

# load_dotenv()


# @activity.defn
# async def query_transaction_summary_and_alert():
#     print("🚀 Activity started")

#     import aiomysql
#     import os
#     import requests

#     try:
#         print("⏳ Connecting to MySQL database...")

#         conn = await aiomysql.connect(
#             host=os.getenv("LDB_HOST"),
#             user=os.getenv("LDB_USER"),
#             password=os.getenv("LDB_PASS"),
#             db=os.getenv("LDB_NAME"),
#             port=int(os.getenv("LDB_PORT", 3306)),
#         )

#         print("✅ Connected to database.")

#         async with conn.cursor() as cur:
#             print("📊 Executing 30-minute transaction summary query...")

#             query = """
#                 SELECT
#                     service,
#                     api_used,
#                     COUNT(*) AS total_transactions,
#                     SUM(CASE WHEN status = 'Fulfilled' THEN 1 ELSE 0 END) AS total_success,
#                     SUM(CASE WHEN status = 'Failed' THEN 1 ELSE 0 END) AS total_failed,
#                     SUM(CASE WHEN status = 'Refunded' THEN 1 ELSE 0 END) AS total_refunded
#                 FROM power_transactionitems
#                 WHERE time_stamp >= NOW() - INTERVAL 30 MINUTE
#                 GROUP BY service, api_used
#                 ORDER BY service, api_used;
#             """

#             await cur.execute(query)
#             rows = await cur.fetchall()

#         conn.close()
#         print("✅ Query executed and DB connection closed.")
#         print(f"ℹ️ Rows returned: {len(rows)}")

#         # ------------------------------------------------------------------
#         # BUILD SLACK MESSAGE
#         # ------------------------------------------------------------------
#         if not rows:
#             message = (
#                 "*⚠️ No Transactions Found*\n"
#                 "No transactions in the last 30 minutes."
#             )
#         else:
#             message = "*🧾 30-Minute Transaction Summary*\n\n"

#             current_service = None

#             for row in rows:
#                 (
#                     service,
#                     api_used,
#                     total_tx,
#                     total_success,
#                     total_failed,
#                     total_refunded
#                 ) = row

#                 # Compute success rate safely
#                 success_rate = (
#                     round((total_success / total_tx) * 100, 2)
#                     if total_tx > 0 else 0
#                 )

#                 # New service block
#                 if service != current_service:
#                     if current_service is not None:
#                         message += "\n"  # spacing between services
#                     message += f"*👉 Service:* `{service}`\n"
#                     current_service = service

#                 # API-level summary
#                 message += (
#                     f"• *API:* `{api_used}`\n"
#                     f"  • Total Transactions: *{total_tx}*\n"
#                     f"  • Success: *{total_success}*\n"
#                     f"  • Failed: *{total_failed}*\n"
#                     f"  • Refunded: *{total_refunded}*\n"
#                     f"  • Success Rate: *{success_rate}%*\n"
#                     "----------------------------------\n"
#                 )

#         # ------------------------------------------------------------------
#         # SEND TO SLACK
#         # ------------------------------------------------------------------
#         slack_webhook_url = os.getenv("LSLACK_WEBHOOK_URL")

#         print("📨 Sending alert to Slack...")
#         response = requests.post(slack_webhook_url, json={"text": message})
#         print(f"🔎 Slack response code: {response.status_code}")

#         if response.status_code != 200:
#             print("❌ Slack error:", response.text)

#         print("✅ Slack alert sent successfully.")
#         return "Slack alert sent."

#     except Exception as e:
#         print("❌ Error during activity execution:", e)
#         raise
from temporalio import activity
from dotenv import load_dotenv

load_dotenv()

@activity.defn
async def query_transaction_summary_and_alert():
    print("🚀 Activity started")

    import aiomysql
    import os
    import requests

    try:
        print("⏳ Connecting to MySQL database...")

        conn = await aiomysql.connect(
            host=os.getenv("LDB_HOST"),
            user=os.getenv("LDB_USER"),
            password=os.getenv("LDB_PASS"),
            db=os.getenv("LDB_NAME"),
            port=int(os.getenv("LDB_PORT", 3306)),
        )

        print("✅ Connected to database.")

        async with conn.cursor() as cur:
            print("📊 Executing 30-minute transaction summary query...")

            # ---- UPDATED QUERY WITH NEW STATUS FIELDS ----
            query = """
                SELECT
                    service,
                    api_used,
                    COUNT(*) AS total_transactions,
                    SUM(CASE WHEN status = 'Fulfilled' THEN 1 ELSE 0 END) AS total_success,
                    SUM(CASE WHEN status = 'Failed' THEN 1 ELSE 0 END) AS total_failed,
                    SUM(CASE WHEN status = 'Refunded' THEN 1 ELSE 0 END) AS total_refunded,
                    SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS total_pending,
                    SUM(CASE WHEN status = 'Reversed' THEN 1 ELSE 0 END) AS total_reversed,
                    SUM(CASE WHEN status = 'Initiated' THEN 1 ELSE 0 END) AS total_initiated,
                    SUM(CASE WHEN status = 'Paid' THEN 1 ELSE 0 END) AS total_paid,
                    SUM(CASE WHEN status = 'Cancelled' THEN 1 ELSE 0 END) AS total_cancelled
                FROM power_transactionitems
                WHERE time_stamp >= NOW() - INTERVAL 30 MINUTE
                GROUP BY service, api_used
                ORDER BY service, api_used;
            """

            await cur.execute(query)
            rows = await cur.fetchall()

        conn.close()
        print("✅ Query executed and DB connection closed.")
        print(f"ℹ️ Rows returned: {len(rows)}")

        # ------------------------------------------------------------------
        # BUILD SLACK MESSAGE
        # ------------------------------------------------------------------
        if not rows:
            message = (
                "*⚠️ No Transactions Found*\n"
                "No transactions in the last 30 minutes."
            )
        else:
            message = "*🧾 30-Minute Transaction Summary*\n\n"

            current_service = None

            for row in rows:
                (
                    service,
                    api_used,
                    total_tx,
                    total_success,
                    total_failed,
                    total_refunded,
                    total_pending,
                    total_reversed,
                    total_initiated,
                    total_paid,
                    total_cancelled
                ) = row

                # Compute success rate safely
                success_rate = (
                    round((total_success / total_tx) * 100, 2)
                    if total_tx > 0 else 0
                )

                # New service block
                if service != current_service:
                    if current_service is not None:
                        message += "\n"  # spacing between services

                    message += f"*👉 Service:* `{service}`\n"
                    current_service = service

                # API-level summary
                message += (
                    f"• *API:* `{api_used}`\n"
                    f"  • Total Transactions: *{total_tx}*\n"
                    f"  • Success: *{total_success}*\n"
                    f"  • Failed: *{total_failed}*\n"
                    f"  • Refunded: *{total_refunded}*\n"
                    f"  • Pending: *{total_pending}*\n"
                    f"  • Reversed: *{total_reversed}*\n"
                    f"  • Initiated: *{total_initiated}*\n"
                    f"  • Paid: *{total_paid}*\n"
                    f"  • Cancelled: *{total_cancelled}*\n"
                    f"  • Success Rate: *{success_rate}%*\n"
                    "----------------------------------\n"
                )
        # ------------------------------------------------------------------
        # SEND TO SLACK
        # ------------------------------------------------------------------
        slack_webhook_url = os.getenv("LSLACK_WEBHOOK_URL")

        print("📨 Sending alert to Slack...")
        response = requests.post(slack_webhook_url, json={"text": message})
        print(f"🔎 Slack response code: {response.status_code}")

        if response.status_code != 200:
            print("❌ Slack error:", response.text)

        print("✅ Slack alert sent successfully.")
        return "Slack alert sent."

    except Exception as e:
        print("❌ Error during activity execution:", e)
        raise
