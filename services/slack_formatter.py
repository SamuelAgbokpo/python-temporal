from __future__ import annotations

from datetime import datetime
from typing import Any


class SlackFormatter:
    @staticmethod
    def format_md_report(metrics: dict[str, Any], date_range: dict[str, tuple[str, str]]) -> str:
        day = date_range.get("day", ("", ""))
        start_date = datetime.strptime(day[0], "%Y-%m-%d %H:%M:%S")
        formatted_date = start_date.strftime("%d %b %Y")

        lines = []
        lines.append(":bar_chart: DAILY BUSINESS REPORT")
        lines.append(f"Date: {formatted_date}")
        lines.append("")
        
        # ==========================================
        # 1. Summary (Executive Summary)
        # ==========================================
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(":chart_with_upwards_trend: EXECUTIVE SUMMARY")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        lines.append("")

        total_sales = metrics.get("total_sales", {})
        total_sales_amount = total_sales.get("total_amount", 0)
        total_sales_count = total_sales.get("transaction_count", 0)

        total_collections = metrics.get("total_collections", {})
        collections_amount = total_collections.get("total", 0)
        collections_count = total_collections.get("count", 0)

        wallet_reversals = metrics.get("wallet_reversals", {})
        reversal_amount = wallet_reversals.get("total", 0)
        reversal_count = wallet_reversals.get("count", 0)

        wallet_funding = metrics.get("wallet_funding", {})
        funding_amount = wallet_funding.get("total", 0)
        funding_count = wallet_funding.get("count", 0)

        lines.append(f"*:moneybag: Total Sales:*               *₦{SlackFormatter._format_compact(total_sales_amount)}* ({SlackFormatter._format_int(total_sales_count)} txns)")
        lines.append(f"*:dollar: Total Collections:*         *₦{SlackFormatter._format_compact(collections_amount)}* ({SlackFormatter._format_int(collections_count)} txns)")
        lines.append(f"*:dollar: Wallet Funding:*            *₦{SlackFormatter._format_compact(funding_amount)}* ({SlackFormatter._format_int(funding_count)} txns)")
        lines.append(f"*:arrows_counterclockwise: Total Reversals:*           *₦{SlackFormatter._format_compact(reversal_amount)}* ({SlackFormatter._format_int(reversal_count)} txns)")

        # Consolidate metrics lists to combine null/unknown under "Others"
        collections_by_method = SlackFormatter._consolidate_items(
            metrics.get("collections_by_payment_method", []),
            "payment_method", "total", "count"
        )
        
        sales_by_provider = SlackFormatter._consolidate_items(
            metrics.get("sales_by_provider", []),
            "service", "totalAmount", "count"
        )
        
        sales_by_user_category = SlackFormatter._consolidate_items(
            metrics.get("sales_by_user_category", []),
            "category", "totalAmount", "transactionCount"
        )
        
        sales_by_payment = SlackFormatter._consolidate_items(
            metrics.get("sales_by_payment_method", []),
            "payment_method", "totalAmount", "count"
        )
        
        sales_by_channel = SlackFormatter._consolidate_items(
            metrics.get("sales_by_channel", []),
            "category", "totalAmount", "transactionCount"
        )

        # ==========================================
        # 2. Collections
        # ==========================================
        lines.append("")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(":coin: COLLECTIONS")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        
        if collections_by_method:
            # Sort collections by amount descending for Top performer
            sorted_collections = sorted(
                [c for c in collections_by_method if c],
                key=lambda x: x.get("total", 0) if x else 0,
                reverse=True
            )
            top_collection_item = sorted_collections[0] if sorted_collections else None
            if top_collection_item:
                top_method_name = top_collection_item.get("payment_method")
                lines.append(f":trophy: Top Method: {top_method_name}")
            lines.append("")

            # Start monospace code block for the table
            lines.append("```")
            lines.append(SlackFormatter._format_header("Method", 24))
            lines.append("-" * 55)
            for item in sorted_collections:
                method = item.get("payment_method")
                total = item.get("total", 0)
                count = item.get("count", 0)
                percentage = (total / collections_amount * 100) if collections_amount > 0 else 0
                
                lines.append(SlackFormatter._format_row(
                    method,
                    f"₦{SlackFormatter._format_compact(total)}",
                    f"{percentage:.1f}%",
                    SlackFormatter._format_int(count),
                    24
                ))
            lines.append("```")
        else:
            lines.append("")
            lines.append("No collections data available")

        # ==========================================
        # 3. Sales by Service
        # ==========================================
        lines.append("")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(":shopping_trolley: SALES BY SERVICE")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")

        if sales_by_provider:
            # Sort by totalAmount descending
            sorted_sales_by_provider = sorted(
                [s for s in sales_by_provider if s],
                key=lambda x: x.get("totalAmount", 0) if x else 0,
                reverse=True
            )
            top_service_item = sorted_sales_by_provider[0] if sorted_sales_by_provider else None
            if top_service_item:
                top_service_name = top_service_item.get("service")
                lines.append(f":trophy: Top Service: {top_service_name}")
            lines.append("")
            
            # Start monospace code block for the table
            lines.append("```")
            lines.append(SlackFormatter._format_header("Service", 24))
            lines.append("-" * 55)
            for item in sorted_sales_by_provider:
                service = item.get("service")
                amount = item.get("totalAmount", 0)
                txns = item.get("count", 0)
                
                percentage = (amount / total_sales_amount * 100) if total_sales_amount > 0 else 0
                lines.append(SlackFormatter._format_row(
                    service,
                    f"₦{SlackFormatter._format_compact(amount)}",
                    f"{percentage:.1f}%",
                    SlackFormatter._format_int(txns),
                    24
                ))
                
                # Add provider breakdown if available
                providers = item.get("api_used", [])
                if providers:
                    sorted_providers = sorted(
                        [p for p in providers if p], 
                        key=lambda x: x.get("totalAmount", 0) if x else 0, 
                        reverse=True
                    )
                    for idx, provider in enumerate(sorted_providers[:4]):
                        provider_name = provider.get("provider")
                        provider_amount = provider.get("totalAmount", 0)
                        provider_txns = provider.get("count", 0)
                        provider_pct = (provider_amount / amount * 100) if amount > 0 else 0
                        connector = "  └─ " if idx == len(sorted_providers[:4]) - 1 else "  ├─ "
                        
                        lines.append(SlackFormatter._format_row(
                            f"{connector}{provider_name}",
                            f"₦{SlackFormatter._format_compact(provider_amount)}",
                            f"{provider_pct:.1f}%",
                            SlackFormatter._format_int(provider_txns),
                            24
                        ))
                # Task 9: Always append a blank line after service group to prevent crowding
                lines.append("")
            lines.append("```")
        else:
            lines.append("")
            lines.append("No sales data available")

        # ==========================================
        # 4. Sales by User Category
        # ==========================================
        lines.append("")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(":busts_in_silhouette: SALES BY USER CATEGORY")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")

        if sales_by_user_category:
            # Sort user categories by totalAmount descending
            sorted_categories = sorted(
                [c for c in sales_by_user_category if c],
                key=lambda x: x.get("totalAmount", 0) if x else 0,
                reverse=True
            )
            top_category_item = sorted_categories[0] if sorted_categories else None
            if top_category_item:
                top_cat_name = top_category_item.get("category")
                lines.append(f":trophy: Top Category: {top_cat_name}")
            lines.append("")
            
            # Start monospace code block for the table
            lines.append("```")
            lines.append(SlackFormatter._format_header("Category", 24))
            lines.append("-" * 55)
            for item in sorted_categories:
                category = item.get("category")
                amount = item.get("totalAmount", 0)
                txns = item.get("transactionCount", 0)
                
                percentage = (amount / total_sales_amount * 100) if total_sales_amount > 0 else 0
                lines.append(SlackFormatter._format_row(
                    category,
                    f"₦{SlackFormatter._format_compact(amount)}",
                    f"{percentage:.1f}%",
                    SlackFormatter._format_int(txns),
                    24
                ))
            lines.append("```")
        else:
            lines.append("")
            lines.append("No user category data available")

        # ==========================================
        # 5. Sales by Payment Method
        # ==========================================
        lines.append("")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(":credit_card: SALES BY PAYMENT METHOD")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")

        if sales_by_payment:
            # Sort payment methods by totalAmount descending
            sorted_payments = sorted(
                [p for p in sales_by_payment if p],
                key=lambda x: x.get("totalAmount", 0) if x else 0,
                reverse=True
            )
            top_payment_item = sorted_payments[0] if sorted_payments else None
            if top_payment_item:
                top_payment_name = top_payment_item.get("payment_method")
                lines.append(f":trophy: Top Method: {top_payment_name}")
            lines.append("")
            
            # Start monospace code block for the table
            lines.append("```")
            lines.append(SlackFormatter._format_header("Payment Method", 28))
            lines.append("-" * 59)
            for item in sorted_payments:
                method = item.get("payment_method")
                amount = item.get("totalAmount", 0)
                txns = item.get("count", 0)
                
                percentage = (amount / total_sales_amount * 100) if total_sales_amount > 0 else 0
                lines.append(SlackFormatter._format_row(
                    method,
                    f"₦{SlackFormatter._format_compact(amount)}",
                    f"{percentage:.1f}%",
                    SlackFormatter._format_int(txns),
                    28
                ))
            lines.append("```")
        else:
            lines.append("")
            lines.append("No payment method data available")

        # ==========================================
        # 6. Sales by Channel
        # ==========================================
        lines.append("")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(":globe_with_meridians: SALES BY CHANNEL")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")

        if sales_by_channel:
            # Sort channels by totalAmount descending
            sorted_channels = sorted(
                [c for c in sales_by_channel if c],
                key=lambda x: x.get("totalAmount", 0) if x else 0,
                reverse=True
            )
            top_channel_item = sorted_channels[0] if sorted_channels else None
            if top_channel_item:
                top_channel_name = top_channel_item.get("category")
                lines.append(f":trophy: Top Channel: {top_channel_name}")
            lines.append("")
            
            # Start monospace code block for the table
            lines.append("```")
            lines.append(SlackFormatter._format_header("Channel", 24))
            lines.append("-" * 55)
            for item in sorted_channels:
                channel = item.get("category")
                amount = item.get("totalAmount", 0)
                txns = item.get("transactionCount", 0)
                
                percentage = (amount / total_sales_amount * 100) if total_sales_amount > 0 else 0
                lines.append(SlackFormatter._format_row(
                    channel,
                    f"₦{SlackFormatter._format_compact(amount)}",
                    f"{percentage:.1f}%",
                    SlackFormatter._format_int(txns),
                    24
                ))
            lines.append("```")
        else:
            lines.append("")
            lines.append("No channel data available")

        # ==========================================
        # 7. Key Insights
        # ==========================================
        lines.append("")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(":bulb: KEY INSIGHTS")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━")
        lines.append("")
        
        insights = []
        total_commission = total_sales.get("total_commission", 0)
        insights.append(f"• *Total Commission Earned*: ₦{SlackFormatter._format_compact(total_commission)}")
        
        if sales_by_provider:
            top_service = max(sales_by_provider, key=lambda x: x.get("totalAmount", 0) if x else 0)
            service_name = top_service.get("service")
            service_amount = top_service.get("totalAmount", 0)
            insights.append(f"• *Top Service*: {service_name} generated ₦{SlackFormatter._format_compact(service_amount)} in sales.")
            
        if sales_by_channel:
            top_channel = max(sales_by_channel, key=lambda x: x.get("totalAmount", 0) if x else 0)
            channel_name = top_channel.get("category")
            insights.append(f"• *Top Channel*: {channel_name} was the leading channel.")
            
        if sales_by_user_category:
            top_cat = max(sales_by_user_category, key=lambda x: x.get("totalAmount", 0) if x else 0)
            cat_name = top_cat.get("category")
            insights.append(f"• *Top Customer Category*: {cat_name} was the highest contributing category.")
            
        reversal_rate = (reversal_amount / total_sales_amount * 100) if total_sales_amount > 0 else 0
        insights.append(f"• *Reversal Rate*: {reversal_rate:.2f}% of sales amount was reversed.")
        
        lines.extend(insights)

        return "\n".join(lines)

    @staticmethod
    def _format_header(name: str, name_width: int = 24) -> str:
        return f"{name:<{name_width}} {'Amount':<10} {'Contrib':>8} {'Txns':>8}"

    @staticmethod
    def _format_row(name: str, amount_str: str, pct_str: str, count_str: str, name_width: int = 24) -> str:
        return f"{name:<{name_width}} {amount_str:<10} ({pct_str:>6}) {count_str:>8}"

    @staticmethod
    def _consolidate_items(
        items: list[dict[str, Any]], 
        key_name: str, 
        amount_key: str = "totalAmount", 
        count_key: str = "transactionCount"
    ) -> list[dict[str, Any]]:
        if not items:
            return []
        
        consolidated = {}
        others_entry = None
        
        for item in items:
            if not item:
                continue
            
            raw_key = item.get(key_name)
            normalized_key = SlackFormatter._normalize_name(raw_key)
            
            amount = item.get(amount_key, 0)
            count = item.get(count_key, 0)
            api_used = item.get("api_used")
            
            if normalized_key == "Others":
                if others_entry is None:
                    others_entry = {
                        key_name: "Others",
                        amount_key: 0.0,
                        count_key: 0
                    }
                    if api_used is not None:
                        others_entry["api_used"] = []
                
                others_entry[amount_key] += float(amount or 0)
                others_entry[count_key] += int(count or 0)
                
                if api_used and "api_used" in others_entry:
                    others_entry["api_used"].extend(api_used)
            else:
                if normalized_key not in consolidated:
                    new_item = dict(item)
                    new_item[key_name] = normalized_key
                    new_item[amount_key] = float(amount or 0)
                    new_item[count_key] = int(count or 0)
                    consolidated[normalized_key] = new_item
                else:
                    consolidated[normalized_key][amount_key] += float(amount or 0)
                    consolidated[normalized_key][count_key] += int(count or 0)
                    if api_used and "api_used" in consolidated[normalized_key]:
                        consolidated[normalized_key]["api_used"].extend(api_used)
        
        result = list(consolidated.values())
        if others_entry is not None:
            result.append(others_entry)
            
        # Consolidate api_used lists for all result items recursively
        for res_item in result:
            if "api_used" in res_item and res_item["api_used"]:
                res_item["api_used"] = SlackFormatter._consolidate_items(
                    res_item["api_used"], "provider", "totalAmount", "count"
                )
                
        return result

    @staticmethod
    def _normalize_name(name: Any) -> str:
        if name is None:
            return "Others"
        name_str = str(name).replace("_", " ").replace("-", " ").strip()
        if not name_str or name_str.lower() == "unknown":
            return "Others"
        
        words = name_str.split()
        normalized_words = []
        for word in words:
            upper_word = word.upper()
            if upper_word in {
                "AEDC", "ACME", "IBEDC", "JED", "KAEDCO", "KEDCO", "PHED", "EEDC", 
                "IKEDC", "YEDC", "API", "SMS", "POS", "WEB", "DSTV", "GOTV", "TV"
            }:
                normalized_words.append(upper_word)
            elif len(word) <= 3:
                normalized_words.append(upper_word)
            else:
                normalized_words.append(word.capitalize())
                
        return " ".join(normalized_words)

    @staticmethod
    def _format_amount(value: Any) -> str:
        try:
            return f"{float(value):,.2f}"
        except (TypeError, ValueError):
            return "0.00"

    @staticmethod
    def _format_compact(value: Any) -> str:
        try:
            num = float(str(value).replace(",", "").replace("₦", "").strip())
        except (TypeError, ValueError):
            return str(value)
        abs_num = abs(num)
        sign = "-" if num < 0 else ""
        if abs_num >= 1_000_000_000:
            return f"{sign}{abs_num / 1_000_000_000:.2f}B"
        if abs_num >= 1_000_000:
            return f"{sign}{abs_num / 1_000_000:.1f}M"
        if abs_num >= 1_000:
            return f"{sign}{abs_num / 1_000:.0f}K"
        return f"{sign}{abs_num:.0f}"

    @staticmethod
    def _format_int(value: Any) -> str:
        try:
            return f"{int(value):,}"
        except (TypeError, ValueError):
            return "0"
