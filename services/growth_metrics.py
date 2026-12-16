from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List
from zoneinfo import ZoneInfo

from repositories.growth_mongo_queries import get_growth_mongo_pipeline
from repositories.growth_postgres_queries import get_growth_postgres_queries
from repositories.growth_mysql_queries import get_growth_mysql_queries
from services.slide_creator import TableDataData, ChartDataData

MongoExecutor = Callable[..., list[dict[str, Any]]]
SqlExecutor = Callable[..., Any]


def _safe_mongo_exec(executor: Any, pipeline: list[dict[str, Any]], title: str | None = None) -> list[dict[str, Any]]:
    try:
        return executor(pipeline, title) or []
    except TypeError:
        return executor(pipeline) or []


def _safe_sql_exec(executor: Any, query: str, params: tuple[Any, ...], title: str | None = None) -> Any:
    try:
        return executor(query, params, title)
    except TypeError:
        return executor(query, params)


def format_platform_name(name: str) -> str:
    name_lower = str(name).strip().lower()
    if name_lower == "ussd":
        return "USSD"
    if name_lower == "whatsapp":
        return "WhatsApp"
    if name_lower in ("web", "mobile"):
        return name_lower.capitalize()
    return name.strip()


def format_provider_name(name: str) -> str:
    if not name:
        return "Unknown"
    name_str = str(name).strip()
    name_lower = name_str.lower()
    
    mapping = {
        "baxi": "Baxi",
        "payu": "PayU",
        "contoso": "Contoso",
        "itex": "Itex",
    }
    if name_lower in mapping:
        return mapping[name_lower]
    
    uppercase_acronyms = {
        "aedc", "bedc", "eedc", "acme", "ibedc", "ikedc", "jedc", "yedc", "kaedco", "kedco", "aes"
    }
    
    parts = name_str.split("-")
    formatted_parts = []
    for part in parts:
        part_lower = part.lower()
        if part_lower in mapping:
            formatted_parts.append(mapping[part_lower])
        elif part_lower in uppercase_acronyms:
            formatted_parts.append(part_lower.upper())
        elif part_lower == "v2":
            formatted_parts.append("v2")
        else:
            formatted_parts.append(part.capitalize())
    return "-".join(formatted_parts)


def calculate_wow(current: float, previous: float) -> str:
    if previous == 0.0:
        if current == 0.0:
            return "0.0%"
        return "+100.0%"
    change = ((current - previous) / previous) * 100.0
    sign = "+" if change >= 0 else ""
    return f"{sign}{change:.1f}%"


@dataclass
class GrowthMetrics:
    mongo_executor: MongoExecutor
    mysql_executor: SqlExecutor
    postgres_executor: SqlExecutor
    tz_name: str = "Africa/Lagos"

    def get_platform_volume_metrics(
        self,
        start: datetime,
        end: datetime,
        history: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Calculates platform transaction volume for:
        - 4 Weeks preceding and including the current week (for the Stacked Column Chart).
        - This Week (Week 4) vs Last Week (Week 3) WoW comparison.
        """
        # Resolve the 4 weekly intervals ending with the current week.
        # Week 4: [start, end)
        # Week 3: [start - 7d, start)
        # Week 2: [start - 14d, start - 7d)
        # Week 1: [start - 21d, start - 14d)
        weeks_bounds = [
            (start - timedelta(days=21), start - timedelta(days=14)),
            (start - timedelta(days=14), start - timedelta(days=7)),
            (start - timedelta(days=7), start),
            (start, end),
        ]

        history = history or []
        weeks_data: list[list[dict[str, Any]]] = []

        for idx, (w_start, w_end) in enumerate(weeks_bounds):
            # Week 4 (current week) is always run raw
            if idx == 3:
                pipeline = get_growth_mongo_pipeline("merchant_transaction_volume_by_platform", w_start, w_end)
                results = _safe_mongo_exec(self.mongo_executor, pipeline, "Platform Volume (Week 4)")
                weeks_data.append(results)
                continue

            # Look up in history
            w_start_str = w_start.strftime("%Y-%m-%d %H:%M:%S")
            w_end_str = w_end.strftime("%Y-%m-%d %H:%M:%S")
            found_in_history = False

            for record in history:
                rec_start = record.get("period_start")
                rec_end = record.get("period_end")
                if rec_start == w_start_str and rec_end == w_end_str:
                    summary = record.get("summary", {}) or {}
                    plat_volume = summary.get("platform_volume", {}) or {}
                    if plat_volume:
                        results = [
                            {"category": plat, "totalAmount": metrics.get("this_week", 0.0)}
                            for plat, metrics in plat_volume.items()
                        ]
                        weeks_data.append(results)
                        found_in_history = True
                        break

            if not found_in_history:
                pipeline = get_growth_mongo_pipeline("merchant_transaction_volume_by_platform", w_start, w_end)
                results = _safe_mongo_exec(self.mongo_executor, pipeline, f"Platform Volume (Historical Week {idx+1})")
                weeks_data.append(results)

        # Collect all unique platform names across all weeks
        platforms = set()
        for week_res in weeks_data:
            for row in week_res:
                plat = row.get("category")
                if plat:
                    platforms.add(format_platform_name(plat))

        sorted_platforms = sorted(list(platforms))

        # Build stacked column chart data
        chart_series = []
        for plat in sorted_platforms:
            values = []
            for week_res in weeks_data:
                amount = 0.0
                for row in week_res:
                    row_plat = format_platform_name(row.get("category") or "")
                    if row_plat == plat:
                        amount = float(row.get("totalAmount", 0.0) or 0.0)
                        break
                values.append(amount)
            chart_series.append({
                "name": plat,
                "values": values,
            })

        chart_data = ChartDataData(
            categories=["Week 1", "Week 2", "Week 3", "Week 4"],
            series=chart_series,
        )

        # Build table rows (This Week is index 3, Last Week is index 2)
        table_rows = []
        for plat in sorted_platforms:
            this_week_val = 0.0
            last_week_val = 0.0
            for row in weeks_data[3]:
                if format_platform_name(row.get("category") or "") == plat:
                    this_week_val = float(row.get("totalAmount", 0.0) or 0.0)
                    break
            for row in weeks_data[2]:
                if format_platform_name(row.get("category") or "") == plat:
                    last_week_val = float(row.get("totalAmount", 0.0) or 0.0)
                    break

            wow_val = calculate_wow(this_week_val, last_week_val)
            table_rows.append([
                plat,
                f"₦{this_week_val:,.2f}",
                f"₦{last_week_val:,.2f}",
                wow_val,
            ])

        table_data = TableDataData(
            headers=["Platform", "This Week", "Last Week", "WoW"],
            rows=table_rows,
        )

        # Create structured summary for MongoDB historical records
        summary = {
            "platform_volume": {
                plat: {
                    "this_week": 0.0,
                    "last_week": 0.0,
                }
                for plat in sorted_platforms
            }
        }
        for plat in sorted_platforms:
            this_week_val = 0.0
            last_week_val = 0.0
            for row in weeks_data[3]:
                if format_platform_name(row.get("category") or "") == plat:
                    this_week_val = float(row.get("totalAmount", 0.0) or 0.0)
                    break
            for row in weeks_data[2]:
                if format_platform_name(row.get("category") or "") == plat:
                    last_week_val = float(row.get("totalAmount", 0.0) or 0.0)
                    break
            summary["platform_volume"][plat]["this_week"] = this_week_val
            summary["platform_volume"][plat]["last_week"] = last_week_val

        return {
            "chart": chart_data,
            "table": table_data,
            "summary": summary,
        }

    def get_merchant_funding_metrics(
        self,
        start: datetime,
        end: datetime,
        history: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Calculates funded vs unfunded merchants split for:
        - 4 Weeks preceding and including the current week (for the 100% Stacked Bar Chart).
        - This Week (Week 4) vs Last Week (Week 3) WoW comparison.
        """
        weeks_bounds = [
            (start - timedelta(days=21), start - timedelta(days=14)),
            (start - timedelta(days=14), start - timedelta(days=7)),
            (start - timedelta(days=7), start),
            (start, end),
        ]

        history = history or []
        weeks_funded_pct: list[float] = []
        weeks_unfunded_pct: list[float] = []
        weeks_funded_count: list[int] = []
        weeks_unfunded_count: list[int] = []

        # MySQL queries are static and run once
        mysql_queries = get_growth_mysql_queries()
        merchant_rows = _safe_sql_exec(self.mysql_executor, mysql_queries["merchant_wallet_mappings"], (), "MySQL Merchant Wallet Mappings") or []
        merchant_wallets = set()
        for row in merchant_rows:
            if len(row) >= 3 and row[2] is not None:
                try:
                    merchant_wallets.add(int(row[2]))
                except ValueError:
                    continue

        total_merchants = len(merchant_wallets)

        for idx, (w_start, w_end) in enumerate(weeks_bounds):
            # Try history lookup first (except Week 4)
            found_in_history = False
            if idx < 3:
                w_start_str = w_start.strftime("%Y-%m-%d %H:%M:%S")
                w_end_str = w_end.strftime("%Y-%m-%d %H:%M:%S")
                for record in history:
                    rec_start = record.get("period_start")
                    rec_end = record.get("period_end")
                    if rec_start == w_start_str and rec_end == w_end_str:
                        summary = record.get("summary", {}) or {}
                        funding_summary = summary.get("merchant_funding", {}) or {}
                        if funding_summary:
                            funded_c = int(funding_summary.get("funded_count", 0))
                            unfunded_c = int(funding_summary.get("unfunded_count", 0))
                            funded_p = float(funding_summary.get("funded_pct", 0.0))
                            unfunded_p = float(funding_summary.get("unfunded_pct", 0.0))
                            
                            weeks_funded_count.append(funded_c)
                            weeks_unfunded_count.append(unfunded_c)
                            weeks_funded_pct.append(funded_p)
                            weeks_unfunded_pct.append(unfunded_p)
                            found_in_history = True
                            break

            if not found_in_history:
                # Query Postgres raw for funding wallet IDs in this week range
                pg_queries = get_growth_postgres_queries()
                funding_rows = _safe_sql_exec(
                    self.postgres_executor,
                    pg_queries["wallet_funding_by_wallet_id"],
                    (w_start, w_end),
                    f"Postgres Wallet Funding (Week {idx+1})"
                ) or []
                
                funded_wallet_ids = set()
                for row in funding_rows:
                    if row and row[0] is not None:
                        try:
                            funded_wallet_ids.add(int(row[0]))
                        except ValueError:
                            continue
                
                # Intersect with merchant wallets
                funded_merchants = merchant_wallets.intersection(funded_wallet_ids)
                funded_c = len(funded_merchants)
                unfunded_c = total_merchants - funded_c
                
                funded_p = (funded_c / total_merchants * 100.0) if total_merchants > 0 else 0.0
                unfunded_p = (unfunded_c / total_merchants * 100.0) if total_merchants > 0 else 0.0

                weeks_funded_count.append(funded_c)
                weeks_unfunded_count.append(unfunded_c)
                weeks_funded_pct.append(funded_p)
                weeks_unfunded_pct.append(unfunded_p)

        # Build chart data
        chart_data = ChartDataData(
            categories=["W1", "W2", "W3", "W4"],
            series=[
                {"name": "Funded", "values": [round(p, 1) for p in weeks_funded_pct]},
                {"name": "Unfunded", "values": [round(p, 1) for p in weeks_unfunded_pct]},
            ]
        )

        # Formulate WoW KPIs using Week 4 (This Week) and Week 3 (Last Week)
        this_week_funded = weeks_funded_count[3]
        last_week_funded = weeks_funded_count[2]
        this_week_unfunded = weeks_unfunded_count[3]
        last_week_unfunded = weeks_unfunded_count[2]

        wow_funded_pct = calculate_wow(this_week_funded, last_week_funded)
        wow_unfunded_pct = calculate_wow(this_week_unfunded, last_week_unfunded)

        # Beside Chart Table
        # Columns: Week | Funded | Unfunded
        table_rows = []
        for idx, week_label in enumerate(["W1", "W2", "W3", "W4"]):
            table_rows.append([
                week_label,
                f"{round(weeks_funded_pct[idx])}%",
                f"{round(weeks_unfunded_pct[idx])}%",
            ])
            
        table_data = TableDataData(
            headers=["Week", "Funded", "Unfunded"],
            rows=table_rows,
        )

        kpis = {
            "Total Funded Merchants": f"{this_week_funded:,} WoW:{last_week_funded:,}|Trend:{wow_funded_pct}",
            "Total Unfunded Merchants": f"{this_week_unfunded:,} WoW:{last_week_unfunded:,}|Trend:{wow_unfunded_pct}",
        }

        # Create structured summary for MongoDB historical records
        summary_data = {
            "merchant_funding": {
                "funded_count": this_week_funded,
                "unfunded_count": this_week_unfunded,
                "funded_pct": weeks_funded_pct[3],
                "unfunded_pct": weeks_unfunded_pct[3],
            }
        }

        return {
            "chart": chart_data,
            "table": table_data,
            "kpis": kpis,
            "summary": summary_data,
        }

    def get_merchant_login_metrics(
        self,
        start: datetime,
        end: datetime,
        history: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Calculates unique merchant login activity for:
        - 4 Weeks preceding and including the current week (for the Line Chart).
        - This Week (Week 4) vs Last Week (Week 3) WoW comparison.
        """
        weeks_bounds = [
            (start - timedelta(days=21), start - timedelta(days=14)),
            (start - timedelta(days=14), start - timedelta(days=7)),
            (start - timedelta(days=7), start),
            (start, end),
        ]

        history = history or []
        weeks_login_count: list[int] = []

        mysql_queries = get_growth_mysql_queries()

        for idx, (w_start, w_end) in enumerate(weeks_bounds):
            # Try history lookup first (except Week 4)
            found_in_history = False
            if idx < 3:
                w_start_str = w_start.strftime("%Y-%m-%d %H:%M:%S")
                w_end_str = w_end.strftime("%Y-%m-%d %H:%M:%S")
                for record in history:
                    rec_start = record.get("period_start")
                    rec_end = record.get("period_end")
                    if rec_start == w_start_str and rec_end == w_end_str:
                        summary = record.get("summary", {}) or {}
                        login_summary = summary.get("merchant_login", {}) or {}
                        if login_summary and "count" in login_summary:
                            weeks_login_count.append(int(login_summary["count"]))
                            found_in_history = True
                            break

            if not found_in_history:
                # Query MySQL raw for unique logins in this week range
                rows = _safe_sql_exec(
                    self.mysql_executor,
                    mysql_queries["merchant_login_count"],
                    (w_start, w_end),
                    f"MySQL Merchant Logins (Week {idx+1})"
                ) or []
                count = 0
                if rows and len(rows) > 0:
                    row = rows[0]
                    if isinstance(row, dict):
                        count = int(row.get("login_count") or 0)
                    elif isinstance(row, (list, tuple)):
                        count = int(row[0] or 0)
                    else:
                        count = int(row or 0)
                weeks_login_count.append(count)

        # Build chart data
        chart_data = ChartDataData(
            categories=["W1", "W2", "W3", "W4"],
            series=[
                {"name": "Logins", "values": weeks_login_count},
            ]
        )

        # Beside Chart Table
        # Columns: Week | Logins
        table_rows = []
        for idx, week_label in enumerate(["W1", "W2", "W3", "W4"]):
            table_rows.append([
                week_label,
                f"{weeks_login_count[idx]:,}",
            ])
            
        table_data = TableDataData(
            headers=["Week", "Logins"],
            rows=table_rows,
        )

        # Formulate WoW KPIs using Week 4 (This Week) and Week 3 (Last Week)
        this_week_logins = weeks_login_count[3]
        last_week_logins = weeks_login_count[2]
        wow_pct = calculate_wow(this_week_logins, last_week_logins)

        kpis = {
            "Total Merchant Logins": f"{this_week_logins:,} WoW:{last_week_logins:,}|Trend:{wow_pct}",
        }

        # Create structured summary for MongoDB historical records
        summary_data = {
            "merchant_login": {
                "count": this_week_logins,
            }
        }

        return {
            "chart": chart_data,
            "table": table_data,
            "kpis": kpis,
            "summary": summary_data,
        }

    def get_adept_growth_metrics(
        self,
        start: datetime,
        end: datetime,
        history: list[dict[str, Any]] | None = None,
        adept_executor: MongoExecutor | None = None,
        mongo_executor: MongoExecutor | None = None,
    ) -> dict[str, Any]:
        """
        Calculates Adept Account Growth (generated vs active accounts) for:
        - 4 Weeks preceding and including the current week (for the Dual Line Chart).
        - This Week (Week 4) vs Last Week (Week 3) WoW comparison.
        """
        weeks_bounds = [
            (start - timedelta(days=21), start - timedelta(days=14)),
            (start - timedelta(days=14), start - timedelta(days=7)),
            (start - timedelta(days=7), start),
            (start, end),
        ]

        history = history or []
        weeks_generated: list[int] = []
        weeks_active: list[int] = []

        # If executors are not provided, fall back to self.mongo_executor
        a_exec = adept_executor or self.mongo_executor
        m_exec = mongo_executor or self.mongo_executor

        for idx, (w_start, w_end) in enumerate(weeks_bounds):
            found_in_history = False
            # Week 4 is always run raw
            if idx < 3:
                w_start_str = w_start.strftime("%Y-%m-%d %H:%M:%S")
                w_end_str = w_end.strftime("%Y-%m-%d %H:%M:%S")
                for record in history:
                    rec_start = record.get("period_start")
                    rec_end = record.get("period_end")
                    if rec_start == w_start_str and rec_end == w_end_str:
                        summary = record.get("summary", {}) or {}
                        adept_summary = summary.get("adept_growth", {}) or {}
                        if adept_summary and "generated" in adept_summary and "active" in adept_summary:
                            weeks_generated.append(int(adept_summary["generated"]))
                            weeks_active.append(int(adept_summary["active"]))
                            found_in_history = True
                            break

            if not found_in_history:
                # Query Mongo for generated accounts in adept_account_items
                gen_pipeline = get_growth_mongo_pipeline("adept_generated_accounts", w_start, w_end)
                gen_results = _safe_mongo_exec(a_exec, gen_pipeline, f"Adept Generated Accounts (Week {idx+1})")
                generated_count = sum(int(row.get("count", 0)) for row in gen_results)

                # Query Mongo for unique active accounts in bill_payment_transaction_items
                active_pipeline = get_growth_mongo_pipeline("adept_active_accounts_total", w_start, w_end)
                active_results = _safe_mongo_exec(m_exec, active_pipeline, f"Adept Active Accounts Total (Week {idx+1})")
                active_count = 0
                if active_results and len(active_results) > 0:
                    active_count = int(active_results[0].get("count", 0))

                weeks_generated.append(generated_count)
                weeks_active.append(active_count)

        # Build chart data
        # Dual Line Chart: Generated Accounts vs Active Accounts
        chart_data = ChartDataData(
            categories=["W1", "W2", "W3", "W4"],
            series=[
                {"name": "Generated Accounts", "values": weeks_generated},
                {"name": "Active Accounts", "values": weeks_active},
            ]
        )

        # Beside Chart Table
        # Columns: Week | Generated | Active
        table_rows = []
        for idx, week_label in enumerate(["W1", "W2", "W3", "W4"]):
            table_rows.append([
                week_label,
                f"{weeks_generated[idx]:,}",
                f"{weeks_active[idx]:,}",
            ])

        table_data = TableDataData(
            headers=["Week", "Generated", "Active"],
            rows=table_rows,
        )

        # Formulate WoW KPIs using Week 4 (This Week) and Week 3 (Last Week)
        this_week_gen = weeks_generated[3]
        last_week_gen = weeks_generated[2]
        this_week_act = weeks_active[3]
        last_week_act = weeks_active[2]

        wow_gen_pct = calculate_wow(this_week_gen, last_week_gen)
        wow_act_pct = calculate_wow(this_week_act, last_week_act)

        kpis = {
            "Total Generated Accounts": f"{this_week_gen:,} WoW:{last_week_gen:,}|Trend:{wow_gen_pct}",
            "Total Active Accounts": f"{this_week_act:,} WoW:{last_week_act:,}|Trend:{wow_act_pct}",
        }

        # Create structured summary for MongoDB historical records
        summary_data = {
            "adept_growth": {
                "generated": this_week_gen,
                "active": this_week_act,
            }
        }

        return {
            "chart": chart_data,
            "table": table_data,
            "kpis": kpis,
            "summary": summary_data,
        }

    def get_adept_channel_metrics(
        self,
        start: datetime,
        end: datetime,
        history: list[dict[str, Any]] | None = None,
        mongo_executor: MongoExecutor | None = None,
    ) -> dict[str, Any]:
        """
        Calculates Adept transaction metrics by channel/platform for:
        - This Week (Week 4) vs Last Week (Week 3) WoW comparison.
        - Plotting on a Horizontal Bar Chart.
        """
        weeks_bounds = [
            (start - timedelta(days=7), start), # Week 3
            (start, end),                       # Week 4
        ]

        history = history or []
        m_exec = mongo_executor or self.mongo_executor

        week3_results = []
        week4_results = []

        # 1. Resolve Week 3 (Previous Week)
        w_start, w_end = weeks_bounds[0]
        w_start_str = w_start.strftime("%Y-%m-%d %H:%M:%S")
        w_end_str = w_end.strftime("%Y-%m-%d %H:%M:%S")
        found_in_history = False

        for record in history:
            rec_start = record.get("period_start")
            rec_end = record.get("period_end")
            if rec_start == w_start_str and rec_end == w_end_str:
                summary = record.get("summary", {}) or {}
                adept_chan_summary = summary.get("adept_channels", {}) or {}
                if adept_chan_summary:
                    week3_results = []
                    for plat, metrics in adept_chan_summary.items():
                        week3_results.append({
                            "platform": plat,
                            "transactionCount": metrics.get("this_week_txn", 0),
                            "totalAmount": metrics.get("this_week_volume", 0.0),
                            "totalCommission": metrics.get("this_week_commission", 0.0),
                        })
                    found_in_history = True
                    break

        if not found_in_history:
            pipeline = get_growth_mongo_pipeline("adept_volume_by_channel", w_start, w_end)
            week3_results = _safe_mongo_exec(m_exec, pipeline, "Adept Channel Volume (Week 3)")

        # 2. Resolve Week 4 (Current Week)
        w_start_4, w_end_4 = weeks_bounds[1]
        pipeline_4 = get_growth_mongo_pipeline("adept_volume_by_channel", w_start_4, w_end_4)
        week4_results = _safe_mongo_exec(m_exec, pipeline_4, "Adept Channel Volume (Week 4)")

        # 3. Aggregate unique platforms/channels mapped dynamically
        platforms_set = set()
        for p in week4_results:
            platforms_set.add(format_platform_name(p.get("platform") or ""))
        for p in week3_results:
            platforms_set.add(format_platform_name(p.get("platform") or ""))

        # Helper to retrieve count, volume, commission for a week's results
        def get_metrics_for_platform(results_list, plat):
            for row in results_list:
                row_plat = format_platform_name(row.get("platform") or "")
                if row_plat == plat:
                    return (
                        int(row.get("transactionCount") or 0),
                        float(row.get("totalAmount") or 0.0),
                        float(row.get("totalCommission") or 0.0),
                    )
            return 0, 0.0, 0.0

        # Sort platforms by Week 4 transaction count descending (secondary alphabetically by name)
        sorted_platforms = sorted(
            list(platforms_set),
            key=lambda x: (-get_metrics_for_platform(week4_results, x)[0], x)
        )

        # Build chart data (Horizontal Bar Chart)
        chart_values = []
        for plat in sorted_platforms:
            w4_txn, _, _ = get_metrics_for_platform(week4_results, plat)
            chart_values.append(w4_txn)

        chart_data = ChartDataData(
            categories=sorted_platforms,
            series=[
                {"name": "Transactions", "values": chart_values}
            ]
        )

        # Build Table rows (ranked by Week 4 counts descending)
        # Columns: Channel | This Week Txn | Last Week Txn | WoW
        table_rows = []
        summary_channels = {}

        for plat in sorted_platforms:
            w4_txn, w4_vol, w4_comm = get_metrics_for_platform(week4_results, plat)
            w3_txn, w3_vol, w3_comm = get_metrics_for_platform(week3_results, plat)

            wow_pct = calculate_wow(w4_txn, w3_txn)
            table_rows.append([
                plat,
                f"{w4_txn:,}",
                f"{w3_txn:,}",
                wow_pct,
            ])

            summary_channels[plat] = {
                "this_week_txn": w4_txn,
                "this_week_volume": w4_vol,
                "this_week_commission": w4_comm,
                "last_week_txn": w3_txn,
                "last_week_volume": w3_vol,
                "last_week_commission": w3_comm,
            }

        table_data = TableDataData(
            headers=["Channel", "This Week", "Last Week", "WoW"],
            rows=table_rows,
        )

        kpis = {
            "Total Adept Transactions": f"{sum(summary_channels[p]['this_week_txn'] for p in sorted_platforms):,}"
        }

        summary_data = {
            "adept_channels": summary_channels
        }

        return {
            "chart": chart_data,
            "table": table_data,
            "kpis": kpis,
            "summary": summary_data,
        }

    def get_adept_disco_metrics(
        self,
        start: datetime,
        end: datetime,
        history: list[dict[str, Any]] | None = None,
        mongo_executor: MongoExecutor | None = None,
    ) -> dict[str, Any]:
        """
        Calculates Adept transaction metrics by DisCo (power utility) for:
        - This Week (Week 4) vs Last Week (Week 3) WoW comparison.
        - Plotting on a Horizontal Bar Chart (ranked by volume).
        """
        weeks_bounds = [
            (start - timedelta(days=7), start), # Week 3
            (start, end),                       # Week 4
        ]

        history = history or []
        m_exec = mongo_executor or self.mongo_executor

        week3_results = []
        week4_results = []

        # Helper to format DisCo name to uppercase
        def format_disco_name(name: str) -> str:
            if not name:
                return "Unknown"
            return str(name).strip().upper()

        # 1. Resolve Week 3 (Previous Week)
        w_start, w_end = weeks_bounds[0]
        w_start_str = w_start.strftime("%Y-%m-%d %H:%M:%S")
        w_end_str = w_end.strftime("%Y-%m-%d %H:%M:%S")
        found_in_history = False

        for record in history:
            rec_start = record.get("period_start")
            rec_end = record.get("period_end")
            if rec_start == w_start_str and rec_end == w_end_str:
                summary = record.get("summary", {}) or {}
                adept_disco_summary = summary.get("adept_discos", {}) or {}
                if adept_disco_summary:
                    util_list = []
                    for d_name, metrics in adept_disco_summary.items():
                        util_list.append({
                            "util": d_name,
                            "totalAmount": metrics.get("this_week_vol", 0.0),
                            "count": metrics.get("this_week_txn", 0),
                        })
                    week3_results = [{
                        "service": "power",
                        "util": util_list
                    }]
                    found_in_history = True
                    break

        if not found_in_history:
            pipeline = get_growth_mongo_pipeline("adept_transactions_by_disco", w_start, w_end)
            week3_results = _safe_mongo_exec(m_exec, pipeline, "Adept DisCo Volume (Week 3)")

        # 2. Resolve Week 4 (Current Week)
        w_start_4, w_end_4 = weeks_bounds[1]
        pipeline_4 = get_growth_mongo_pipeline("adept_transactions_by_disco", w_start_4, w_end_4)
        week4_results = _safe_mongo_exec(m_exec, pipeline_4, "Adept DisCo Volume (Week 4)")

        # Helper to retrieve totalAmount, count for a disco from week's results
        def get_disco_metrics(results_list, disco):
            power_doc = None
            for doc in results_list:
                if str(doc.get("service") or "").strip().lower() == "power":
                    power_doc = doc
                    break
            if power_doc:
                for item in power_doc.get("util", []):
                    item_util = format_disco_name(item.get("util") or "")
                    if item_util == disco:
                        return float(item.get("totalAmount") or 0.0), int(item.get("count") or 0)
            return 0.0, 0

        # 3. Aggregate unique discos mapped dynamically
        discos_set = set()
        for doc in week4_results:
            if str(doc.get("service") or "").strip().lower() == "power":
                for item in doc.get("util", []):
                    discos_set.add(format_disco_name(item.get("util") or ""))
        for doc in week3_results:
            if str(doc.get("service") or "").strip().lower() == "power":
                for item in doc.get("util", []):
                    discos_set.add(format_disco_name(item.get("util") or ""))

        # Sort discos by Week 4 volume descending (secondary alphabetically by name)
        sorted_discos = sorted(
            list(discos_set),
            key=lambda x: (-get_disco_metrics(week4_results, x)[0], x)
        )

        # Build chart data (Horizontal Bar Chart)
        chart_values = []
        for d in sorted_discos:
            w4_vol, _ = get_disco_metrics(week4_results, d)
            chart_values.append(w4_vol)

        chart_data = ChartDataData(
            categories=sorted_discos,
            series=[
                {"name": "Volume", "values": chart_values}
            ]
        )

        # Build Table rows (ranked by Week 4 volumes descending)
        # Columns: DisCo | This Week | Last Week | WoW
        table_rows = []
        summary_discos = {}

        for d in sorted_discos:
            w4_vol, w4_txn = get_disco_metrics(week4_results, d)
            w3_vol, w3_txn = get_disco_metrics(week3_results, d)

            wow_pct = calculate_wow(w4_vol, w3_vol)
            table_rows.append([
                d,
                f"₦{w4_vol:,.2f}",
                f"₦{w3_vol:,.2f}",
                wow_pct,
            ])

            summary_discos[d] = {
                "this_week_vol": w4_vol,
                "this_week_txn": w4_txn,
                "last_week_vol": w3_vol,
                "last_week_txn": w3_txn,
            }

        table_data = TableDataData(
            headers=["DisCo", "This Week", "Last Week", "WoW"],
            rows=table_rows,
        )

        kpis = {
            "Total DisCo Volume": f"₦{sum(summary_discos[d]['this_week_vol'] for d in sorted_discos):,.2f}"
        }

        summary_data = {
            "adept_discos": summary_discos
        }

        return {
            "chart": chart_data,
            "table": table_data,
            "kpis": kpis,
            "summary": summary_data,
        }

    def get_adept_provider_metrics(
        self,
        start: datetime,
        end: datetime,
        history: list[dict[str, Any]] | None = None,
        mongo_executor: MongoExecutor | None = None,
    ) -> dict[str, Any]:
        """
        Calculates Adept transaction metrics by service provider for:
        - This Week (Week 4) vs Last Week (Week 3) WoW comparison.
        - Plotting on a Horizontal Bar Chart (Top 10 providers ranked by volume).
        """
        weeks_bounds = [
            (start - timedelta(days=7), start), # Week 3
            (start, end),                       # Week 4
        ]

        history = history or []
        m_exec = mongo_executor or self.mongo_executor

        week3_aggregated_vol = {}
        week3_aggregated_count = {}
        week3_aggregated_comm = {}

        # 1. Resolve Week 3 (Previous Week)
        w_start, w_end = weeks_bounds[0]
        w_start_str = w_start.strftime("%Y-%m-%d %H:%M:%S")
        w_end_str = w_end.strftime("%Y-%m-%d %H:%M:%S")
        found_in_history = False

        for record in history:
            rec_start = record.get("period_start")
            rec_end = record.get("period_end")
            if rec_start == w_start_str and rec_end == w_end_str:
                summary = record.get("summary", {}) or {}
                adept_prov_summary = summary.get("adept_providers", {}) or {}
                if adept_prov_summary:
                    for prov_name, metrics in adept_prov_summary.items():
                        week3_aggregated_vol[prov_name] = metrics.get("this_week_vol", 0.0)
                        week3_aggregated_count[prov_name] = metrics.get("this_week_txn", 0)
                        week3_aggregated_comm[prov_name] = metrics.get("this_week_commission", 0.0)
                    found_in_history = True
                    break

        if not found_in_history:
            pipeline = get_growth_mongo_pipeline("adept_provider_performance", w_start, w_end)
            week3_results = _safe_mongo_exec(m_exec, pipeline, "Adept Provider Performance (Week 3)")
            for doc in week3_results:
                for item in doc.get("api_used", []):
                    prov_raw = item.get("provider") or ""
                    prov_formatted = format_provider_name(prov_raw)
                    week3_aggregated_vol[prov_formatted] = week3_aggregated_vol.get(prov_formatted, 0.0) + float(item.get("totalAmount") or 0.0)
                    week3_aggregated_count[prov_formatted] = week3_aggregated_count.get(prov_formatted, 0) + int(item.get("count") or 0)
                    week3_aggregated_comm[prov_formatted] = week3_aggregated_comm.get(prov_formatted, 0.0) + float(item.get("totalCommission") or 0.0)

        # 2. Resolve Week 4 (Current Week)
        w_start_4, w_end_4 = weeks_bounds[1]
        pipeline_4 = get_growth_mongo_pipeline("adept_provider_performance", w_start_4, w_end_4)
        week4_results = _safe_mongo_exec(m_exec, pipeline_4, "Adept Provider Performance (Week 4)")

        week4_aggregated_vol = {}
        week4_aggregated_count = {}
        week4_aggregated_comm = {}
        for doc in week4_results:
            for item in doc.get("api_used", []):
                prov_raw = item.get("provider") or ""
                prov_formatted = format_provider_name(prov_raw)
                week4_aggregated_vol[prov_formatted] = week4_aggregated_vol.get(prov_formatted, 0.0) + float(item.get("totalAmount") or 0.0)
                week4_aggregated_count[prov_formatted] = week4_aggregated_count.get(prov_formatted, 0) + int(item.get("count") or 0)
                week4_aggregated_comm[prov_formatted] = week4_aggregated_comm.get(prov_formatted, 0.0) + float(item.get("totalCommission") or 0.0)

        # 3. Combine and Sort unique providers by Week 4 volume descending
        all_providers = set(week4_aggregated_vol.keys()).union(set(week3_aggregated_vol.keys()))
        sorted_providers = sorted(
            list(all_providers),
            key=lambda x: (-week4_aggregated_vol.get(x, 0.0), x)
        )
        top_10_providers = sorted_providers[:10]

        # Build chart data (Horizontal Bar Chart)
        chart_values = []
        for prov in top_10_providers:
            chart_values.append(week4_aggregated_vol.get(prov, 0.0))

        chart_data = ChartDataData(
            categories=top_10_providers,
            series=[
                {"name": "Volume", "values": chart_values}
            ]
        )

        # Build Table rows (ranked by Week 4 volumes descending)
        # Columns: Provider | This Week | Last Week | Change
        table_rows = []
        summary_providers = {}

        for prov in top_10_providers:
            w4_vol = week4_aggregated_vol.get(prov, 0.0)
            w3_vol = week3_aggregated_vol.get(prov, 0.0)
            wow_pct = calculate_wow(w4_vol, w3_vol)
            table_rows.append([
                prov,
                f"₦{w4_vol:,.2f}",
                f"₦{w3_vol:,.2f}",
                wow_pct,
            ])

        for prov in sorted_providers:
            summary_providers[prov] = {
                "this_week_vol": week4_aggregated_vol.get(prov, 0.0),
                "this_week_txn": week4_aggregated_count.get(prov, 0),
                "this_week_commission": week4_aggregated_comm.get(prov, 0.0),
                "last_week_vol": week3_aggregated_vol.get(prov, 0.0),
                "last_week_txn": week3_aggregated_count.get(prov, 0),
                "last_week_commission": week3_aggregated_comm.get(prov, 0.0),
            }

        table_data = TableDataData(
            headers=["Provider", "This Week", "Last Week", "Change"],
            rows=table_rows,
        )

        kpis = {
            "Total Provider Volume": f"₦{sum(week4_aggregated_vol.get(p, 0.0) for p in sorted_providers):,.2f}"
        }

        summary_data = {
            "adept_providers": summary_providers
        }

        return {
            "chart": chart_data,
            "table": table_data,
            "kpis": kpis,
            "summary": summary_data,
        }

    def get_cashier_health_metrics(
        self,
        start: datetime,
        end: datetime,
        history: list[dict[str, Any]] | None = None,
        cashier_executor: MongoExecutor | None = None,
    ) -> dict[str, Any]:
        """
        Calculates Cashier Health metrics (pending remittance, outstanding amounts) for:
        - 4 Weeks preceding and including the current week (for the Line Chart).
        - This Week (Week 4) vs Last Week (Week 3) WoW comparison.
        """
        weeks_bounds = [
            (start - timedelta(days=21), start - timedelta(days=14)),
            (start - timedelta(days=14), start - timedelta(days=7)),
            (start - timedelta(days=7), start),
            (start, end),
        ]

        history = history or []
        weeks_pending_outstanding: list[float] = []
        weeks_pending_expected: list[float] = []
        weeks_pending_remitted: list[float] = []
        weeks_pending_count: list[int] = []
        
        weeks_total_expected: list[float] = []
        weeks_total_remitted: list[float] = []
        weeks_total_outstanding: list[float] = []
        
        this_week_breakdown: list[dict[str, Any]] = []

        c_exec = cashier_executor or self.mongo_executor

        for idx, (w_start, w_end) in enumerate(weeks_bounds):
            found_in_history = False
            if idx < 3:
                w_start_str = w_start.strftime("%Y-%m-%d %H:%M:%S")
                w_end_str = w_end.strftime("%Y-%m-%d %H:%M:%S")
                for record in history:
                    rec_start = record.get("period_start")
                    rec_end = record.get("period_end")
                    if rec_start == w_start_str and rec_end == w_end_str:
                        summary = record.get("summary", {}) or {}
                        cashier_summary = summary.get("cashier_health", {}) or {}
                        if cashier_summary and "pending_outstanding" in cashier_summary:
                            weeks_pending_count.append(int(cashier_summary.get("pending_count", 0)))
                            weeks_pending_expected.append(float(cashier_summary.get("pending_expected", 0.0)))
                            weeks_pending_remitted.append(float(cashier_summary.get("pending_remitted", 0.0)))
                            weeks_pending_outstanding.append(float(cashier_summary.get("pending_outstanding", 0.0)))
                            
                            weeks_total_expected.append(float(cashier_summary.get("total_expected", 0.0)))
                            weeks_total_remitted.append(float(cashier_summary.get("total_remitted", 0.0)))
                            weeks_total_outstanding.append(float(cashier_summary.get("total_outstanding", 0.0)))
                            found_in_history = True
                            break

            if not found_in_history:
                pipeline = get_growth_mongo_pipeline("cashier_remittance_summary", w_start, w_end)
                results = _safe_mongo_exec(c_exec, pipeline, f"Cashier Remittance Summary (Week {idx+1})")
                
                pending_count = 0
                pending_expected = 0.0
                pending_remitted = 0.0
                total_expected = 0.0
                total_remitted = 0.0
                
                for row in results:
                    status = str(row.get("payment_status") or "").strip().lower()
                    count = int(row.get("count") or 0)
                    expected = float(row.get("total_expected_sum") or 0.0)
                    remitted = float(row.get("total_remitted_sum") or 0.0)
                    
                    total_expected += expected
                    total_remitted += remitted
                    
                    if status == "pending":
                        pending_count = count
                        pending_expected = expected
                        pending_remitted = remitted
                    
                    if idx == 3:
                        this_week_breakdown.append({
                            "status": row.get("payment_status") or "unknown",
                            "count": count,
                            "expected": expected,
                            "remitted": remitted,
                            "outstanding": expected - remitted
                        })
                
                pending_outstanding = pending_expected - pending_remitted
                total_outstanding = total_expected - total_remitted
                
                weeks_pending_count.append(pending_count)
                weeks_pending_expected.append(pending_expected)
                weeks_pending_remitted.append(pending_remitted)
                weeks_pending_outstanding.append(pending_outstanding)
                
                weeks_total_expected.append(total_expected)
                weeks_total_remitted.append(total_remitted)
                weeks_total_outstanding.append(total_outstanding)

        chart_data = ChartDataData(
            categories=["W1", "W2", "W3", "W4"],
            series=[
                {"name": "Pending Remittance", "values": weeks_pending_outstanding},
            ]
        )

        table_rows = []
        for idx, week_label in enumerate(["W1", "W2", "W3", "W4"]):
            exp = weeks_total_expected[idx]
            rem = weeks_total_remitted[idx]
            out = weeks_total_outstanding[idx]
            rate_pct = f"{(rem / exp * 100):.1f}%" if exp > 0 else "0.0%"
            table_rows.append([
                week_label,
                f"₦{exp:,.2f}",
                f"₦{rem:,.2f}",
                f"₦{out:,.2f}",
                rate_pct,
            ])

        table_data = TableDataData(
            headers=["Week", "Expected", "Remitted", "Outstanding", "Remittance Rate"],
            rows=table_rows,
        )

        this_week_pending = weeks_pending_outstanding[3]
        last_week_pending = weeks_pending_outstanding[2]
        wow_pct = calculate_wow(this_week_pending, last_week_pending)

        kpis = {
            "Pending Remittance": f"₦{this_week_pending:,.2f} WoW:₦{last_week_pending:,.2f}|Trend:{wow_pct}",
        }

        summary_data = {
            "cashier_health": {
                "pending_count": weeks_pending_count[3],
                "pending_expected": weeks_pending_expected[3],
                "pending_remitted": weeks_pending_remitted[3],
                "pending_outstanding": weeks_pending_outstanding[3],
                "total_expected": weeks_total_expected[3],
                "total_remitted": weeks_total_remitted[3],
                "total_outstanding": weeks_total_outstanding[3],
                "status_breakdown": this_week_breakdown,
            }
        }

        return {
            "chart": chart_data,
            "table": table_data,
            "kpis": kpis,
            "summary": summary_data,
        }
