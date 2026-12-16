from datetime import datetime
from pathlib import Path
import time

from pptx import Presentation

from slides.slide_creator import ChartDataData, HeaderData, SlideCreator, TableDataData

from .adept_metrics import (
    build_fifth_slide_agent_performance,
    build_first_slide_data,
    build_fourth_slide_disco_distribution,
    build_seventh_slide_tpv_by_disco,
    build_second_slide_daily_transactions,
    build_sixth_slide_user_usage_by_disco,
    build_third_slide_daily_revenue,
)
from .config import Settings
from .general_metrics import (
    build_channel_analytics_highlights,
    build_channel_by_util_stacked,
    build_customer_behaviour,
    build_daily_sales_count,
    build_merchant_activity_metrics,
    build_merchant_performance,
    build_payment_channel_growth,
    build_platform_channel_growth,
    build_platform_kpi_snapshot,
    build_sales_count_by_channel_projection,
    build_service_transaction_count_growth,
    build_service_volume_growth,
    build_total_users_trend,
    build_user_usage_by_util,
    build_product_mix,
    build_transaction_success_rate_by_channel,
    build_user_dynamics,
    build_utility_distribution,
    build_weekly_growth,
    build_provider_performance_by_service,
)
from .mongo import mongo_collection
from .user_mgt_metrics import (
    build_adept_analytics,
    build_adept_account_source_this_week,
    build_adept_operational_kpis,
    build_adept_success_rate_by_channel,
    build_adept_success_rate_by_provider,
    build_adept_failure_rate_by_channel,
    build_adept_failure_rate_by_provider,
    build_service_volume_by_service,
    build_service_count_by_service,
    build_cashier_remittance_kpis,
    build_cashier_total_transaction_volume_by_service,
    build_cashier_total_transaction_count_by_service,
    build_top_10_cashiers_by_volume,
    build_top_10_cashiers_by_count,
    build_bottom_10_cashiers_by_volume,
    build_bottom_10_cashiers_by_count,
    build_approved_breakdown,
    build_funded_merchant_status,
    build_merchant_analytics,
    build_sub_user_service_transaction_count_growth,
    build_sub_user_service_volume_growth,
    build_sub_user_activity_status,
    build_top_active_users_by_count,
    build_top_active_users_by_volume,
    build_user_analytics,
    build_signup_source_split,
    build_signup_source_split_new_merchants_this_week,
    build_user_signup_source_split_this_week,
    build_total_new_users_trend,
    build_transactions_by_user_type,
    build_unapproved_breakdown,
    build_weekly_growth_snapshot,
)


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

def _general_cover_counts(
    channel_insights_data,
    channel_slide_data,
    projection_slide_data,
    daily_sales_data,
    success_rate_data,
    channel_by_util_data,
    user_dynamics_data,
    total_users_trend_data,
    user_usage_by_util_data,
    total_new_users_trend_data,
    transactions_by_user_type_data,
    weekly_growth_snapshot_data,
    channel_analytics_data,
    slide1_data,
    slide2_data,
    slide3_data,
    slide4_data,
    slide5_data,
    slide6_data,
    slide7_data,
    service_volume_data,
) -> tuple[int, int, int]:
    slide_count = 22
    metric_count = (
        3
        + len(channel_slide_data.categories)
        + len(projection_slide_data.categories)
        + len(daily_sales_data.categories)
        + len(success_rate_data.categories)
        + len(channel_by_util_data.categories)
        + 3
        + len(total_users_trend_data.categories)
        + len(user_usage_by_util_data.categories)
        + len(total_new_users_trend_data.categories)
        + len(transactions_by_user_type_data.categories)
        + len(weekly_growth_snapshot_data.metrics)
        + 3
        + len(slide1_data.metrics)
        + len(slide2_data.categories)
        + len(slide3_data.categories)
        + len(slide4_data.categories)
        + len(slide5_data.categories)
        + len(slide6_data.metrics)
        + len(slide7_data.categories)
        + len(service_volume_data.categories)
    )
    chart_count = 15
    return slide_count, metric_count, chart_count


def _scoped_cover_counts(
    first_slide_data,
    second_slide_data,
    fourth_slide_data,
    fifth_slide_data,
    sixth_slide_data,
    seventh_slide_data,
) -> tuple[int, int, int]:
    slide_count = 8
    metric_count = (
        len(first_slide_data.metrics)
        + len(second_slide_data.categories)
        + len(fourth_slide_data.categories)
        + len(fifth_slide_data.rows)
        + len(sixth_slide_data.categories)
        + len(seventh_slide_data.categories)
    )
    chart_count = 5
    return slide_count, metric_count, chart_count


def create_first_slide_report(settings: Settings) -> Path:
    if settings.report_payment_method:
        return _create_method_scoped_report(settings)
    return _create_general_platform_report(settings)


def _create_general_platform_report(settings: Settings) -> Path:
    mute_slides_35_to_53 = True

    def _format_metric_with_change(current: int, previous: int) -> str:
        if previous == 0:
            change = "+0.0%"
        else:
            change = f"{((current - previous) / previous) * 100:+.1f}%"
        return f"{current:,} {change}"

    import time as _time

    def _log(msg: str) -> None:
        print(f"[{_time.strftime('%H:%M:%S')}] {msg}", flush=True)

    with mongo_collection(settings) as collection:
        cashier_collection = collection.database[settings.mongo_cashier_collection]
        _log("Building merchant performance...")
        slide7_data = build_merchant_performance(collection)
        _log("Building service volume growth...")
        service_volume_data = build_service_volume_growth(collection)
        _log("Building service transaction count growth...")
        service_transaction_count_data = build_service_transaction_count_growth(collection)

        if not mute_slides_35_to_53:
            _log("Building platform channel growth...")
            channel_slide_data = build_platform_channel_growth(collection)
            _log("Building sales count projection...")
            projection_slide_data = build_sales_count_by_channel_projection(collection, top_channels=4)
            _log("Building daily sales...")
            daily_sales_data = build_daily_sales_count(collection)
            _log("Building success rate...")
            success_rate_data = build_transaction_success_rate_by_channel(collection)
            _log("Building channel by util...")
            channel_by_util_data = build_channel_by_util_stacked(collection)
            _log("Building user dynamics...")
            user_dynamics_data = build_user_dynamics(collection)
            _log("Building total users trend...")
            total_users_trend_data = build_total_users_trend(collection)
            _log("Building user usage by util...")
            user_usage_by_util_data = build_user_usage_by_util(collection)
            _log("Building new users trend...")
            total_new_users_trend_data = build_total_new_users_trend(collection, settings)
            _log("Building transactions by user type...")
            transactions_by_user_type_data = build_transactions_by_user_type(collection, settings)
            _log("Building weekly growth snapshot...")
            weekly_growth_snapshot_data = build_weekly_growth_snapshot(collection, settings)
            _log("Building channel analytics...")
            channel_analytics_data = build_channel_analytics_highlights(collection)
            _log("Building platform KPI snapshot...")
            slide1_data = build_platform_kpi_snapshot(collection)
            _log("Building weekly growth...")
            slide2_data = build_weekly_growth(collection)
            _log("Building product mix...")
            slide3_data = build_product_mix(collection)
            _log("Building payment channel growth...")
            slide4_data = build_payment_channel_growth(collection)
            _log("Building utility distribution...")
            slide5_data = build_utility_distribution(collection)
            _log("Building customer behaviour...")
            slide6_data = build_customer_behaviour(collection)
        _log("Building merchant analytics (MySQL)...")
        merchant_analytics_data = build_merchant_analytics(collection, settings)
        _log("Building user analytics (MySQL)...")
        user_analytics_data = build_user_analytics(collection, settings)
        _log("Building signup source split from inception (MySQL+Postgres)...")
        signup_source_split_data = build_signup_source_split(settings)
        _log("Building signup source split this week...")
        signup_source_split_new_this_week_data = build_signup_source_split_new_merchants_this_week(collection, settings)
        _log("Building user signup source split this week...")
        user_signup_source_split_data = build_user_signup_source_split_this_week(collection, settings)
        _log("Building sub-user activity status (30 days)...")
        sub_user_activity_data = build_sub_user_activity_status(collection, settings)
        _log("Building sub-user service volume growth...")
        sub_user_service_volume_data = build_sub_user_service_volume_growth(collection, settings)
        _log("Building sub-user service transaction count growth...")
        sub_user_service_transaction_count_data = build_sub_user_service_transaction_count_growth(collection, settings)
        _log("Building top active users by count...")
        top_active_users_count_data = build_top_active_users_by_count(collection, settings)
        _log("Building top active users by volume...")
        top_active_users_data = build_top_active_users_by_volume(collection, settings)
        _log("Building adept analytics...")
        adept_analytics_data = build_adept_analytics(collection, settings)
        _log("Building adept account source distribution...")
        adept_source_data = build_adept_account_source_this_week(collection, settings)
        _log("Building adept operational KPIs...")
        adept_operational_kpi_data = build_adept_operational_kpis(collection, settings)
        _log("Building adept success rate by channel...")
        adept_success_rate_channel_data = build_adept_success_rate_by_channel(collection, settings)
        _log("Building adept success rate by provider...")
        adept_success_rate_provider_data = build_adept_success_rate_by_provider(collection, settings)
        _log("Building adept failure rate by channel...")
        adept_failure_rate_channel_data = build_adept_failure_rate_by_channel(collection, settings)
        _log("Building adept failure rate by provider...")
        adept_failure_rate_provider_data = build_adept_failure_rate_by_provider(collection, settings)
        _log("Building service volume by service...")
        service_volume_by_service_data = build_service_volume_by_service(collection)
        _log("Building service count by service...")
        service_count_by_service_data = build_service_count_by_service(collection)
        _log("Building cashier remittance KPIs...")
        cashier_remittance_kpi_data = build_cashier_remittance_kpis(
            collection,
            cashier_collection,
        )
        _log("Building cashier total transaction volume by service...")
        cashier_service_volume_data = build_cashier_total_transaction_volume_by_service(
            collection,
            cashier_collection,
        )
        _log("Building cashier total transaction count by service...")
        cashier_service_count_data = build_cashier_total_transaction_count_by_service(
            collection,
            cashier_collection,
        )
        _log("Building top 10 cashiers by volume...")
        top_10_cashiers_by_volume_data = build_top_10_cashiers_by_volume(
            collection,
            cashier_collection,
        )
        _log("Building top 10 cashiers by count...")
        top_10_cashiers_by_count_data = build_top_10_cashiers_by_count(
            collection,
            cashier_collection,
        )
        _log("Building bottom 10 cashiers by volume...")
        bottom_10_cashiers_by_volume_data = build_bottom_10_cashiers_by_volume(
            collection,
            cashier_collection,
        )
        _log("Building bottom 10 cashiers by count...")
        bottom_10_cashiers_by_count_data = build_bottom_10_cashiers_by_count(
            collection,
            cashier_collection,
        )
        _log("Building approved breakdown...")
        approved_breakdown_data = build_approved_breakdown(collection, settings)
        _log("Building merchant activity metrics...")
        merchant_activity_data = build_merchant_activity_metrics(collection)
        _log("Building unapproved breakdown...")
        unapproved_breakdown_data = build_unapproved_breakdown(collection, settings)
        _log("Building provider performance by service...")
        provider_perf_power_data = build_provider_performance_by_service(collection, "power", top_n=10)
        provider_perf_data_data = build_provider_performance_by_service(collection, "data", top_n=10)
        provider_perf_airtime_data = build_provider_performance_by_service(collection, "airtime", top_n=10)
        provider_perf_tv_data = build_provider_performance_by_service(collection, "tv", top_n=10)
    _log("Building funded merchant status...")
    funded_merchant_status_data = build_funded_merchant_status(settings)
    _log("All data built. Generating slides...")

    presentation = SlideCreator.create_presentation_with_template_cover()
    slide_creator = SlideCreator(presentation)

    if len(presentation.slides) == 0:
        slide_creator.create_cover_slide(
            title="Weekly Business Report",
            subtitle="Platform Performance Overview",
        )
    else:
        if mute_slides_35_to_53:
            slide_creator.customize_template_cover(
                reporting_period_subtitle="Selected sections only",
                kpi_cards=[],
            )
        else:
            slide_creator.customize_template_cover(
                reporting_period_subtitle=slide1_data.subtitle,
                kpi_cards=[],
            )

    # Merchant Analytics slide — placed immediately after the cover slide.
    slide_creator.create_merchant_analytics_slide(
        total_approved=_format_metric_with_change(
            merchant_analytics_data.total_approved,
            merchant_analytics_data.total_approved_previous,
        ),
        total_unapproved=_format_metric_with_change(
            merchant_analytics_data.total_unapproved,
            merchant_analytics_data.total_unapproved_previous,
        ),
        new_approved_this_week=f"{merchant_analytics_data.new_approved_this_week:,}",
        new_unapproved_this_week=f"{merchant_analytics_data.new_unapproved_this_week:,}",
    )

    signup_source_split_slide = slide_creator.create_slide(
        HeaderData(
            title="Signup Source Split",
            subtitle=signup_source_split_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_percent_stacked_bar_chart(
        signup_source_split_slide,
        ChartDataData(
            categories=signup_source_split_data.categories,
            series=[
                {"name": "Approved", "values": signup_source_split_data.approved_percentages},
                {"name": "Unapproved", "values": signup_source_split_data.unapproved_percentages},
            ],
        ),
    )

    signup_source_split_new_this_week_slide = slide_creator.create_slide(
        HeaderData(
            title="Signup Source Split (New Merchants This Week)",
            subtitle=signup_source_split_new_this_week_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_percent_stacked_bar_chart(
        signup_source_split_new_this_week_slide,
        ChartDataData(
            categories=signup_source_split_new_this_week_data.categories,
            series=[
                {"name": "Approved", "values": signup_source_split_new_this_week_data.approved_percentages},
                {"name": "Unapproved", "values": signup_source_split_new_this_week_data.unapproved_percentages},
            ],
        ),
    )

    approved_breakdown_slide = slide_creator.create_slide(
        HeaderData(
            title="Approved Breakdown",
            subtitle="Approved startup and registered businesses, plus unfunded merchants",
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_metrics(
        approved_breakdown_slide,
        {
            "Total Startup Business Approved": _format_metric_with_change(
                approved_breakdown_data.total_startup_approved,
                approved_breakdown_data.total_startup_approved_previous,
            ),
            "Total Registered Business Approved": _format_metric_with_change(
                approved_breakdown_data.total_registered_approved,
                approved_breakdown_data.total_registered_approved_previous,
            ),
            "Total Unfunded Merchants": _format_metric_with_change(
                approved_breakdown_data.total_unfunded_merchants,
                approved_breakdown_data.total_unfunded_merchants_previous,
            ),
        },
        cards_per_row=3,
    )

    approved_breakdown_continuation_slide = slide_creator.create_slide(
        HeaderData(
            title="Approved Breakdown",
            subtitle="Funded merchants: total and active vs inactive split",
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_metrics(
        approved_breakdown_continuation_slide,
        {
            "Total Funded Merchants": f"{funded_merchant_status_data.total_funded_merchants:,}",
        },
        left=0.9,
        top=3.35,
        card_width=4.9,
        card_height=1.95,
        cards_per_row=1,
    )
    slide_creator.add_donut_chart(
        approved_breakdown_continuation_slide,
        ChartDataData(
            categories=["Active", "Inactive"],
            series=[
                {
                    "name": "Funded Merchant Status",
                    "values": [
                        funded_merchant_status_data.funded_active_merchants,
                        funded_merchant_status_data.funded_inactive_merchants,
                    ],
                }
            ],
        ),
        left=6.15,
        top=3.05,
        width=5.6,
        height=3.3,
    )

    unapproved_breakdown_slide = slide_creator.create_slide(
        HeaderData(
            title="Unapproved Breakdown",
            subtitle="Unapproved merchant mix and KYC dropoff stage",
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_metrics(
        unapproved_breakdown_slide,
        {
            "Total Unapproved Merchant": _format_metric_with_change(
                unapproved_breakdown_data.total_unapproved_merchants,
                unapproved_breakdown_data.total_unapproved_merchants_previous,
            ),
            "Total Unapproved Startup": _format_metric_with_change(
                unapproved_breakdown_data.total_unapproved_startup,
                unapproved_breakdown_data.total_unapproved_startup_previous,
            ),
            "Total Unapproved Registered Business": _format_metric_with_change(
                unapproved_breakdown_data.total_unapproved_registered,
                unapproved_breakdown_data.total_unapproved_registered_previous,
            ),
        },
        left=0.58,
        top=2.05,
        card_width=3.98,
        card_height=1.78,
        gap=0.2,
        cards_per_row=3,
    )
    slide_creator.add_horizontal_stage_bars(
        unapproved_breakdown_slide,
        title="Unapproved Merchants Dropoff-Stage",
        stages=[
            ("KYC Not Started", unapproved_breakdown_data.kyc_not_started),
            ("KYC In Progress", unapproved_breakdown_data.kyc_in_progress),
        ],
        left=0.88,
        top=4.45,
        width=11.2,
        bar_height=0.34,
        row_gap=0.92,
    )

    merchant_activity_slide = slide_creator.create_slide(
        HeaderData(
            title="Merchant Activity Status",
            subtitle=merchant_activity_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_metrics(
        merchant_activity_slide,
        merchant_activity_data.metrics,
        cards_per_row=2,
    )

    top_active_merchants_slide = slide_creator.create_slide(
        HeaderData(
            title="Top 10 Active Merchants (By Volume)",
            subtitle=slide7_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        top_active_merchants_slide,
        ChartDataData(
            categories=slide7_data.categories,
            series=[
                {"name": "Last Week", "values": slide7_data.last_week_values},
                {"name": "This Week", "values": slide7_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    service_volume_slide = slide_creator.create_slide(
        HeaderData(
            title="Total Volume by Service",
            subtitle=service_volume_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        service_volume_slide,
        ChartDataData(
            categories=service_volume_data.categories,
            series=[
                {"name": "Last Week", "values": service_volume_data.last_week_values},
                {"name": "This Week", "values": service_volume_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    service_transaction_count_slide = slide_creator.create_slide(
        HeaderData(
            title="Transaction Count by Service",
            subtitle=service_transaction_count_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        service_transaction_count_slide,
        ChartDataData(
            categories=service_transaction_count_data.categories,
            series=[
                {"name": "Last Week", "values": service_transaction_count_data.last_week_values},
                {"name": "This Week", "values": service_transaction_count_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    # --- Provider Performance by Service Slides ---
    # --- Provider Performance by Service Slides (Clustered Bar Chart) ---
    for perf_data, label in [
        (provider_perf_power_data, "Power"),
        (provider_perf_data_data, "Data"),
        (provider_perf_airtime_data, "Airtime"),
        (provider_perf_tv_data, "TV"),
    ]:
        slide = slide_creator.create_slide(
            HeaderData(
                title=f"Top 10 Providers - {label}",
                subtitle=perf_data.subtitle,
                logo=None,
                show_date=False,
            )
        )
        slide_creator.add_bar_chart(
            slide,
            ChartDataData(
                categories=perf_data.categories,
                series=[
                    {"name": "Last Week", "values": perf_data.last_week_values},
                    {"name": "This Week", "values": perf_data.this_week_values},
                ],
            ),
            show_wow=False,
        )

    # New slide after slide 11: User Analytics (replica style of Merchant Analytics)
    slide_creator.create_merchant_analytics_slide(
        total_approved=f"{user_analytics_data.total_signup_users_inception:,}",
        total_unapproved="",
        new_approved_this_week=f"{user_analytics_data.total_new_signup_users_this_week:,}",
        new_unapproved_this_week="",
        title="User Analytics",
        card_overrides=[
            (f"{user_analytics_data.total_signup_users_inception:,}", "Total Sign Up Users\n(Inception)"),
            (f"{user_analytics_data.total_new_signup_users_this_week:,}", "Total New Sign Up Users\nThis Week"),
        ],
    )

    # New slide after slide 12: User Signup Source Split (sub-users this week)
    user_signup_source_split_slide = slide_creator.create_slide(
        HeaderData(
            title="User Signup Source Split (This Week)",
            subtitle=user_signup_source_split_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_percent_stacked_bar_chart(
        user_signup_source_split_slide,
        ChartDataData(
            categories=user_signup_source_split_data.categories,
            series=[
                {"name": "Approved", "values": user_signup_source_split_data.approved_percentages},
                {"name": "Unapproved", "values": user_signup_source_split_data.unapproved_percentages},
            ],
        ),
    )

    # New slide after slide 13: User activity status in the last 30 days
    sub_user_activity_slide = slide_creator.create_slide(
        HeaderData(
            title="User Activity Status (30 days)",
            subtitle=sub_user_activity_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_metrics(
        sub_user_activity_slide,
        sub_user_activity_data.metrics,
        cards_per_row=2,
    )

    # Move slide 16 directly after sub-user activity status
    sub_user_service_volume_slide = slide_creator.create_slide(
        HeaderData(
            title="Total Amount by Service (Sub-Users)",
            subtitle=sub_user_service_volume_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        sub_user_service_volume_slide,
        ChartDataData(
            categories=sub_user_service_volume_data.categories,
            series=[
                {"name": "Last Week", "values": sub_user_service_volume_data.last_week_values},
                {"name": "This Week", "values": sub_user_service_volume_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    # New slide after total amount by service: Total transaction count by service for users
    sub_user_service_count_slide = slide_creator.create_slide(
        HeaderData(
            title="Total Transaction Count by Service (Sub-Users)",
            subtitle=sub_user_service_transaction_count_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        sub_user_service_count_slide,
        ChartDataData(
            categories=sub_user_service_transaction_count_data.categories,
            series=[
                {"name": "Last Week", "values": sub_user_service_transaction_count_data.last_week_values},
                {"name": "This Week", "values": sub_user_service_transaction_count_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    # New slide after total amount by service: Top 10 active users by count
    top_active_users_count_slide = slide_creator.create_slide(
        HeaderData(
            title="Top 10 Active Users (By Count)",
            subtitle=top_active_users_count_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        top_active_users_count_slide,
        ChartDataData(
            categories=top_active_users_count_data.categories,
            series=[
                {"name": "Last Week", "values": top_active_users_count_data.last_week_values},
                {"name": "This Week", "values": top_active_users_count_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    # New slide before Channel Analytics: Top 10 Active Users by Volume
    top_active_users_slide = slide_creator.create_slide(
        HeaderData(
            title="Top 10 Active Users (By Total Amount)",
            subtitle=top_active_users_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        top_active_users_slide,
        ChartDataData(
            categories=top_active_users_data.categories,
            series=[
                {"name": "Last Week", "values": top_active_users_data.last_week_values},
                {"name": "This Week", "values": top_active_users_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    adept_analytics_slide = slide_creator.create_slide(
        HeaderData(
            title="Adept Analytics",
            subtitle=adept_analytics_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_metrics(
        adept_analytics_slide,
        adept_analytics_data.metrics,
        left=0.45,
        top=1.85,
        card_width=2.8,
        card_height=1.5,
        gap=0.15,
        cards_per_row=4,
    )

    adept_source_slide = slide_creator.create_slide(
        HeaderData(
            title="Source of Adept Accounts Generated (This Week)",
            subtitle=adept_source_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_horizontal_bar_chart(
        adept_source_slide,
        ChartDataData(
            categories=adept_source_data.categories,
            series=[
                {"name": "Accounts", "values": adept_source_data.values},
            ],
        ),
    )

    adept_operations_kpi_slide = slide_creator.create_slide(
        HeaderData(
            title="Adept Operations Performance",
            subtitle=adept_operational_kpi_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_metrics(
        adept_operations_kpi_slide,
        adept_operational_kpi_data.metrics,
        left=1.45,
        top=1.85,
        card_width=3.98,
        card_height=1.7,
        gap=0.35,
        cards_per_row=2,
    )

    adept_success_rate_channel_slide = slide_creator.create_slide(
        HeaderData(
            title="Success Rate Channel",
            subtitle=adept_success_rate_channel_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        adept_success_rate_channel_slide,
        ChartDataData(
            categories=adept_success_rate_channel_data.categories,
            series=[
                {"name": "Last Week", "values": adept_success_rate_channel_data.last_week_values},
                {"name": "This Week", "values": adept_success_rate_channel_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    adept_success_rate_provider_slide = slide_creator.create_slide(
        HeaderData(
            title="Success Rate Provider",
            subtitle=adept_success_rate_provider_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        adept_success_rate_provider_slide,
        ChartDataData(
            categories=adept_success_rate_provider_data.categories,
            series=[
                {"name": "Last Week", "values": adept_success_rate_provider_data.last_week_values},
                {"name": "This Week", "values": adept_success_rate_provider_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    adept_failure_rate_channel_slide = slide_creator.create_slide(
        HeaderData(
            title="Failure Rate Channel",
            subtitle=adept_failure_rate_channel_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        adept_failure_rate_channel_slide,
        ChartDataData(
            categories=adept_failure_rate_channel_data.categories,
            series=[
                {"name": "Last Week", "values": adept_failure_rate_channel_data.last_week_values},
                {"name": "This Week", "values": adept_failure_rate_channel_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    adept_failure_rate_provider_slide = slide_creator.create_slide(
        HeaderData(
            title="Failure Rate Provider",
            subtitle=adept_failure_rate_provider_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        adept_failure_rate_provider_slide,
        ChartDataData(
            categories=adept_failure_rate_provider_data.categories,
            series=[
                {"name": "Last Week", "values": adept_failure_rate_provider_data.last_week_values},
                {"name": "This Week", "values": adept_failure_rate_provider_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    service_volume_by_service_slide = slide_creator.create_slide(
        HeaderData(
            title="Volume by Service",
            subtitle=service_volume_by_service_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        service_volume_by_service_slide,
        ChartDataData(
            categories=service_volume_by_service_data.categories,
            series=[
                {"name": "Last Week", "values": service_volume_by_service_data.last_week_values},
                {"name": "This Week", "values": service_volume_by_service_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    service_count_by_service_slide = slide_creator.create_slide(
        HeaderData(
            title="Count by Service",
            subtitle=service_count_by_service_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        service_count_by_service_slide,
        ChartDataData(
            categories=service_count_by_service_data.categories,
            series=[
                {"name": "Last Week", "values": service_count_by_service_data.last_week_values},
                {"name": "This Week", "values": service_count_by_service_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    cashier_remittance_kpi_slide = slide_creator.create_slide(
        HeaderData(
            title="Cashier Remittance KPIs",
            subtitle=cashier_remittance_kpi_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_metrics(
        cashier_remittance_kpi_slide,
        cashier_remittance_kpi_data.metrics,
        left=0.55,
        top=1.85,
        card_width=5.95,
        card_height=2.0,
        gap=0.25,
        cards_per_row=2,
    )

    cashier_total_transaction_volume_slide = slide_creator.create_slide(
        HeaderData(
            title="cashier total transaction volumn",
            subtitle=cashier_service_volume_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        cashier_total_transaction_volume_slide,
        ChartDataData(
            categories=cashier_service_volume_data.categories,
            series=[
                {"name": "Last Week", "values": cashier_service_volume_data.last_week_values},
                {"name": "This Week", "values": cashier_service_volume_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    cashier_total_transaction_count_slide = slide_creator.create_slide(
        HeaderData(
            title="cashier total transaction count",
            subtitle=cashier_service_count_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        cashier_total_transaction_count_slide,
        ChartDataData(
            categories=cashier_service_count_data.categories,
            series=[
                {"name": "Last Week", "values": cashier_service_count_data.last_week_values},
                {"name": "This Week", "values": cashier_service_count_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    top_10_cashiers_by_volume_slide = slide_creator.create_slide(
        HeaderData(
            title="Top 10 Performing Cashiers (By Volume)",
            subtitle=top_10_cashiers_by_volume_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        top_10_cashiers_by_volume_slide,
        ChartDataData(
            categories=top_10_cashiers_by_volume_data.categories,
            series=[
                {"name": "Last Week", "values": top_10_cashiers_by_volume_data.last_week_values},
                {"name": "This Week", "values": top_10_cashiers_by_volume_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    top_10_cashiers_by_count_slide = slide_creator.create_slide(
        HeaderData(
            title="Top 10 Performing Cashiers (By Count)",
            subtitle=top_10_cashiers_by_count_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        top_10_cashiers_by_count_slide,
        ChartDataData(
            categories=top_10_cashiers_by_count_data.categories,
            series=[
                {"name": "Last Week", "values": top_10_cashiers_by_count_data.last_week_values},
                {"name": "This Week", "values": top_10_cashiers_by_count_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    bottom_10_cashiers_by_volume_slide = slide_creator.create_slide(
        HeaderData(
            title="Bottom 10 Performing Cashiers (By Volume)",
            subtitle=bottom_10_cashiers_by_volume_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        bottom_10_cashiers_by_volume_slide,
        ChartDataData(
            categories=bottom_10_cashiers_by_volume_data.categories,
            series=[
                {"name": "Last Week", "values": bottom_10_cashiers_by_volume_data.last_week_values},
                {"name": "This Week", "values": bottom_10_cashiers_by_volume_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    bottom_10_cashiers_by_count_slide = slide_creator.create_slide(
        HeaderData(
            title="Bottom 10 Performing Cashiers (By Count)",
            subtitle=bottom_10_cashiers_by_count_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        bottom_10_cashiers_by_count_slide,
        ChartDataData(
            categories=bottom_10_cashiers_by_count_data.categories,
            series=[
                {"name": "Last Week", "values": bottom_10_cashiers_by_count_data.last_week_values},
                {"name": "This Week", "values": bottom_10_cashiers_by_count_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    if mute_slides_35_to_53:
        return _save_presentation(presentation, settings.output_file)

    channel_slide = slide_creator.create_slide(
        HeaderData(
            title="Platform Channel Growth",
            subtitle=channel_slide_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        channel_slide,
        ChartDataData(
            categories=channel_slide_data.categories,
            series=[
                {"name": "Last Week", "values": channel_slide_data.last_week_values},
                {"name": "This Week", "values": channel_slide_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    projection_slide = slide_creator.create_slide(
        HeaderData(
            title="Sales Count by Channel (Projection Over Time)",
            subtitle=projection_slide_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_line_chart(
        projection_slide,
        ChartDataData(
            categories=projection_slide_data.categories,
            series=projection_slide_data.series,
        ),
        show_wow=False,
        show_data_labels=False,
        non_week_line_width=2.4,
        left=0.4080,
        top=1.5171,
        width=12.3218,
        height=5.4370,
    )

    daily_sales_slide = slide_creator.create_slide(
        HeaderData(
            title="Daily Sales Count",
            subtitle=daily_sales_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        daily_sales_slide,
        ChartDataData(
            categories=daily_sales_data.categories,
            series=[
                {"name": "Last Week", "values": daily_sales_data.last_week_values},
                {"name": "This Week", "values": daily_sales_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    success_rate_slide = slide_creator.create_slide(
        HeaderData(
            title="Transaction Success Rate by Channel",
            subtitle=success_rate_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        success_rate_slide,
        ChartDataData(
            categories=success_rate_data.categories,
            series=[
                {"name": "Last Week", "values": success_rate_data.last_week_values},
                {"name": "This Week", "values": success_rate_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    channel_by_util_slide = slide_creator.create_slide(
        HeaderData(
            title="Channel by Util",
            subtitle=channel_by_util_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_stacked_bar_chart(
        channel_by_util_slide,
        ChartDataData(
            categories=channel_by_util_data.categories,
            series=channel_by_util_data.series,
        ),
    )

    channel_analytics_slide = slide_creator.create_slide(
        HeaderData(
            title="Channel Analytics",
            subtitle=None,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_channel_analytics_metrics(
        channel_analytics_slide,
        most_used_channel_from_last_week=channel_analytics_data.most_used_channel_from_last_week,
        channels_with_uptrend=channel_analytics_data.channels_with_uptrend,
        channel_with_downtrend=channel_analytics_data.channel_with_downtrend,
    )

    slide_creator.create_template_channel_analytics_slide(
        users_new_channel=user_dynamics_data.user_growth_last_vs_this_week,
        top_channel_growth=user_dynamics_data.returning_users,
        current_most_used_channel=user_dynamics_data.churn_rate,
        title="User Analytics",
        left_label="User Growth (Last Week vs This Week)",
        middle_label="Returning Users",
        right_label="Churn Rate",
        left_value_show_change_on_next_line=True,
    )

    total_users_slide = slide_creator.create_slide(
        HeaderData(
            title="Total Users - This Week vs Last Week",
            subtitle=total_users_trend_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_line_chart(
        total_users_slide,
        ChartDataData(
            categories=total_users_trend_data.categories,
            series=[
                {"name": "Last Week", "values": total_users_trend_data.last_week_values},
                {"name": "This Week", "values": total_users_trend_data.this_week_values},
            ],
        ),
        show_wow=False,
        left=0.4080,
        top=1.5171,
        width=12.3218,
        height=5.4370,
    )

    user_usage_by_util_slide = slide_creator.create_slide(
        HeaderData(
            title="User Usage by Util",
            subtitle=user_usage_by_util_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        user_usage_by_util_slide,
        ChartDataData(
            categories=user_usage_by_util_data.categories,
            series=[
                {"name": "Last Week", "values": user_usage_by_util_data.last_week_values},
                {"name": "This Week", "values": user_usage_by_util_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    total_new_users_slide = slide_creator.create_slide(
        HeaderData(
            title="Total New Users - This Week vs Last Week",
            subtitle=total_new_users_trend_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_line_chart(
        total_new_users_slide,
        ChartDataData(
            categories=total_new_users_trend_data.categories,
            series=[
                {"name": "Last Week", "values": total_new_users_trend_data.last_week_values},
                {"name": "This Week", "values": total_new_users_trend_data.this_week_values},
            ],
        ),
        show_wow=False,
        left=0.4080,
        top=1.5171,
        width=12.3218,
        height=5.4370,
    )

    transactions_by_user_type_slide = slide_creator.create_slide(
        HeaderData(
            title="Total Transactions by Users",
            subtitle=transactions_by_user_type_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        transactions_by_user_type_slide,
        ChartDataData(
            categories=transactions_by_user_type_data.categories,
            series=[
                {
                    "name": "Last Week",
                    "values": transactions_by_user_type_data.last_week_values,
                },
                {
                    "name": "This Week",
                    "values": transactions_by_user_type_data.this_week_values,
                },
            ],
        ),
        show_wow=False,
    )

    weekly_growth_snapshot_slide = slide_creator.create_slide(
        HeaderData(
            title="KPI Overview of Weekly Growth Snapshot",
            subtitle=weekly_growth_snapshot_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_metrics(weekly_growth_snapshot_slide, weekly_growth_snapshot_data.metrics)

    slide1 = slide_creator.create_slide(
        HeaderData(
            title="Platform KPI Snapshot",
            subtitle=slide1_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_metrics(slide1, slide1_data.metrics)

    slide2 = slide_creator.create_slide(
        HeaderData(
            title="Weekly Growth",
            subtitle=slide2_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        slide2,
        ChartDataData(
            categories=slide2_data.categories,
            series=[
                {"name": "Last Week", "values": slide2_data.last_week_values},
                {"name": "This Week", "values": slide2_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    slide3 = slide_creator.create_slide(
        HeaderData(
            title="Product Mix",
            subtitle=slide3_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_pie_chart(
        slide3,
        ChartDataData(
            categories=slide3_data.categories,
            series=[{"name": "Transactions", "values": slide3_data.values}],
        ),
    )

    slide4 = slide_creator.create_slide(
        HeaderData(
            title="Payment Channel Growth",
            subtitle=slide4_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        slide4,
        ChartDataData(
            categories=slide4_data.categories,
            series=[
                {"name": "Last Week", "values": slide4_data.last_week_values},
                {"name": "This Week", "values": slide4_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    slide5 = slide_creator.create_slide(
        HeaderData(
            title="Utility Distribution",
            subtitle=slide5_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_pie_chart(
        slide5,
        ChartDataData(
            categories=slide5_data.categories,
            series=[{"name": "Transactions", "values": slide5_data.values}],
        ),
    )

    slide6 = slide_creator.create_slide(
        HeaderData(
            title="Customer Behaviour",
            subtitle=slide6_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_metrics(slide6, slide6_data.metrics)

    slide7 = slide_creator.create_slide(
        HeaderData(
            title="Merchant Performance",
            subtitle=slide7_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        slide7,
        ChartDataData(
            categories=slide7_data.categories,
            series=[
                {"name": "Last Week", "values": slide7_data.last_week_values},
                {"name": "This Week", "values": slide7_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    return _save_presentation(presentation, settings.output_file)


def _create_method_scoped_report(settings: Settings) -> Path:
    with mongo_collection(settings) as collection:
        first_slide_data = build_first_slide_data(
            collection,
            settings.report_payment_method,
        )
        second_slide_data = build_second_slide_daily_transactions(
            collection,
            settings.report_payment_method,
        )
        third_slide_data = build_third_slide_daily_revenue(
            collection,
            settings.report_payment_method,
        )
        fourth_slide_data = build_fourth_slide_disco_distribution(
            collection,
            settings.report_payment_method,
        )
        fifth_slide_data = build_fifth_slide_agent_performance(
            collection,
            payment_method=settings.report_payment_method,
        )
        sixth_slide_data = build_sixth_slide_user_usage_by_disco(
            collection,
            settings.report_payment_method,
        )
        seventh_slide_data = build_seventh_slide_tpv_by_disco(
            collection,
            settings.report_payment_method,
        )

    presentation = SlideCreator.create_presentation_with_template_cover()
    slide_creator = SlideCreator(presentation)

    if len(presentation.slides) == 0:
        slide_creator.create_cover_slide(
            title="Weekly Payment Report",
            subtitle=f"Payment Method: {settings.report_payment_method.upper()}",
        )
    else:
        slide_creator.customize_template_cover(
            reporting_period_subtitle=first_slide_data.subtitle,
            kpi_cards=[],
        )

    slide = slide_creator.create_slide(
        HeaderData(
            title="Payment Weekly Snapshot",
            subtitle=first_slide_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_metrics(slide, first_slide_data.metrics)

    slide_two = slide_creator.create_slide(
        HeaderData(
            title="Daily Transactions (This Week vs Last Week)",
            subtitle=second_slide_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        slide_two,
        ChartDataData(
            categories=second_slide_data.categories,
            series=[
                {"name": "Last Week", "values": second_slide_data.last_week_values},
                {"name": "This Week", "values": second_slide_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    slide_three = slide_creator.create_slide(
        HeaderData(
            title="Daily Revenue (WoW)",
            subtitle=third_slide_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_line_chart(
        slide_three,
        ChartDataData(
            categories=third_slide_data.categories,
            series=[
                {"name": "Last Week", "values": third_slide_data.last_week_values},
                {"name": "This Week", "values": third_slide_data.this_week_values},
            ],
        ),
        show_wow=True,
        wow_decimals=1,
    )

    slide_four = slide_creator.create_slide(
        HeaderData(
            title="Distribution by Disco",
            subtitle=fourth_slide_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_pie_chart(
        slide_four,
        ChartDataData(
            categories=fourth_slide_data.categories,
            series=[
                {
                    "name": "Transactions",
                    "values": fourth_slide_data.values,
                }
            ],
        ),
    )

    slide_five = slide_creator.create_slide(
        HeaderData(
            title="Top Agents by TPV",
            subtitle=fifth_slide_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_table_chart(
        slide_five,
        TableDataData(
            headers=fifth_slide_data.headers,
            rows=fifth_slide_data.rows,
        ),
    )

    slide_six = slide_creator.create_slide(
        HeaderData(
            title="User Usage by Disco",
            subtitle=sixth_slide_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        slide_six,
        ChartDataData(
            categories=sixth_slide_data.categories,
            series=[
                {"name": "Last Week", "values": sixth_slide_data.last_week_values},
                {"name": "This Week", "values": sixth_slide_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    slide_seven = slide_creator.create_slide(
        HeaderData(
            title="TPV by Disco",
            subtitle=seventh_slide_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        slide_seven,
        ChartDataData(
            categories=seventh_slide_data.categories,
            series=[
                {"name": "Last Week", "values": seventh_slide_data.last_week_values},
                {"name": "This Week", "values": seventh_slide_data.this_week_values},
            ],
        ),
        show_wow=True,
        wow_decimals=1,
    )

    _log("Saving presentation...")
    result = _save_presentation(presentation, settings.output_file)
    _log(f"Saved: {result}")
    return result


def _save_presentation(presentation: Presentation, output_file: Path) -> Path:
    try:
        presentation.save(str(output_file))
        return output_file
    except PermissionError:
        fallback_file = output_file.with_name(
            f"{output_file.stem}_{datetime.now():%Y%m%d_%H%M%S}{output_file.suffix}"
        )
        presentation.save(str(fallback_file))
        return fallback_file
