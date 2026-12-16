from datetime import datetime
from pathlib import Path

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
    build_sales_count_by_service,
    build_provider_performance_by_service,
    build_service_failure_rate_monthly,
    build_service_success_rate_monthly,
    build_service_volume_growth,
)
from .mongo import mongo_collection
from .user_mgt_metrics import (
    build_merchant_kyc_summary_table,
)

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

    import time as _time

    def _log(msg: str) -> None:
        print(f"[{_time.strftime('%H:%M:%S')}] {msg}", flush=True)

    with mongo_collection(settings) as collection:
        _log("Building service volume growth...")
        service_volume_data = build_service_volume_growth(collection)
        _log("Building monthly service success-rate trend...")
        service_success_rate_monthly_data = build_service_success_rate_monthly(collection)
        _log("Building monthly service failure-rate trend...")
        service_failure_rate_monthly_data = build_service_failure_rate_monthly(collection)

        _log("Building merchant KYC summary table (MySQL)...")
        merchant_kyc_summary_data = build_merchant_kyc_summary_table(collection, settings)
        _log("Building sales count by service (MongoDB)...")
        sales_count_by_service_data = build_sales_count_by_service(collection)
        provider_service_list = ["POWER", "DATA", "AIRTIME", "TV"]
        provider_performance_by_service_data = {}
        for service in provider_service_list:
            _log(f"Building provider performance for {service}...")
            provider_performance_by_service_data[service] = build_provider_performance_by_service(
                collection,
                service,
                top_n=10,
            )
    _log("All data built. Generating slides...")

    presentation = SlideCreator.create_presentation_with_template_cover()
    slide_creator = SlideCreator(presentation)

    if len(presentation.slides) == 0:
        slide_creator.create_cover_slide(
            title="Accelerate Operations Analytics",
            subtitle="Weekly Report",
        )
    else:
        if mute_slides_35_to_53:
            slide_creator.customize_template_cover(
                reporting_period_subtitle="Selected sections only",
                kpi_cards=[],
                brand_title="Accelerate Operations Analytics",
            )
        else:
            slide_creator.customize_template_cover(
                reporting_period_subtitle=slide1_data.subtitle,
                kpi_cards=[],
            )

    merchant_kyc_summary_slide = slide_creator.create_slide(
        HeaderData(
            title="Merchant KYC Summary",
            subtitle=merchant_kyc_summary_data.subtitle,
            logo=None,
            show_date=True,
        )
    )
    slide_creator.add_table_chart(
        merchant_kyc_summary_slide,
        TableDataData(
            headers=merchant_kyc_summary_data.headers,
            rows=merchant_kyc_summary_data.rows,
        ),
        left=0.65,
        top=1.65,
        width=12.05,
        height=4.85,
        center_text=True,
    )

    # Sales Count by Service slide
    sales_count_by_service_slide = slide_creator.create_slide(
        HeaderData(
            title="Sales Count by Service",
            subtitle=sales_count_by_service_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        sales_count_by_service_slide,
        ChartDataData(
            categories=sales_count_by_service_data.categories,
            series=[
                {"name": "Last Week", "values": sales_count_by_service_data.last_week_values},
                {"name": "This Week", "values": sales_count_by_service_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    for service in provider_service_list:
        provider_performance_data = provider_performance_by_service_data[service]
        provider_performance_slide = slide_creator.create_slide(
            HeaderData(
                title=f"{service} Provider Performance",
                subtitle=provider_performance_data.subtitle,
                logo=None,
                show_date=False,
            )
        )
        slide_creator.add_bar_chart(
            provider_performance_slide,
            ChartDataData(
                categories=provider_performance_data.categories,
                series=[
                    {"name": "Last Week", "values": provider_performance_data.last_week_values},
                    {"name": "This Week", "values": provider_performance_data.this_week_values},
                ],
            ),
            show_wow=False,
        )

    # Sales Volume by Service slide
    sales_volume_by_service_slide = slide_creator.create_slide(
        HeaderData(
            title="Sales Volume by Service",
            subtitle=service_volume_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_bar_chart(
        sales_volume_by_service_slide,
        ChartDataData(
            categories=service_volume_data.categories,
            series=[
                {"name": "Last Week", "values": service_volume_data.last_week_values},
                {"name": "This Week", "values": service_volume_data.this_week_values},
            ],
        ),
        show_wow=False,
    )

    # Monthly Success Rate by Service slide
    success_rate_by_service_slide = slide_creator.create_slide(
        HeaderData(
            title="Success Rate by Service",
            subtitle=service_success_rate_monthly_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_line_chart(
        success_rate_by_service_slide,
        ChartDataData(
            categories=service_success_rate_monthly_data.categories,
            series=service_success_rate_monthly_data.series,
        ),
        show_data_labels=False,
        percent_axis=True,
        left=0.55,
        top=1.65,
        width=12.0,
        height=5.15,
    )

    # Monthly Failure Rate by Service slide
    failure_rate_by_service_slide = slide_creator.create_slide(
        HeaderData(
            title="Failure Rate by Service",
            subtitle=service_failure_rate_monthly_data.subtitle,
            logo=None,
            show_date=False,
        )
    )
    slide_creator.add_line_chart(
        failure_rate_by_service_slide,
        ChartDataData(
            categories=service_failure_rate_monthly_data.categories,
            series=service_failure_rate_monthly_data.series,
        ),
        show_data_labels=False,
        percent_axis=True,
        left=0.55,
        top=1.65,
        width=12.0,
        height=5.15,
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
            brand_title="Accelerate Operations Analytics",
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
