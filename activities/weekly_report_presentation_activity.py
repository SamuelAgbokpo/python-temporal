import re
import os
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

import boto3
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt
from temporalio import activity

logger = logging.getLogger(__name__)

def _hex_to_rgb(value: str) -> RGBColor:
    value = value.lstrip("#")
    return RGBColor(int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


BG_COLOR = _hex_to_rgb("FFFFFF")
PRIMARY_TEXT = _hex_to_rgb("000000")
SECONDARY_TEXT = _hex_to_rgb("000000")
ACCENT = _hex_to_rgb("DB4718")
POSITIVE = _hex_to_rgb("198F51")
NEGATIVE = _hex_to_rgb("DC2626")
MUTED = _hex_to_rgb("CFCFCF")
WEEK_BEFORE_BAR = _hex_to_rgb("667799")

BODY_FONT = "Airbnb Cereal App"
COVER_FONT = "Plus Jakarta Sans"


def _build_s3_key(prefix: str, filename: str, timestamp: str) -> str:
    clean_prefix = (prefix or "").strip().strip("/")
    dt = _parse_datetime(timestamp or "") or datetime.utcnow()
    folder = f"{dt.strftime('%Y/%m')}"
    if clean_prefix:
        return f"{clean_prefix}/{folder}/{filename}"
    return f"{folder}/{filename}"


def _upload_ppt_to_s3(local_path: Path, filename: str, timestamp: str) -> str | None:
    bucket = os.getenv("WEEKLY_REPORT_S3_BUCKET", "").strip()
    if not bucket:
        return None

    prefix = os.getenv("WEEKLY_REPORT_S3_PREFIX", "weekly-reports/").strip()
    region = os.getenv("AWS_REGION", "us-east-2").strip()
    key = _build_s3_key(prefix, filename, timestamp)

    # S3 upload disabled. Keep local path only.
    # s3 = boto3.client("s3", region_name=region)
    # s3.upload_file(str(local_path), bucket, key)
    # return f"s3://{bucket}/{key}"
    return None


def _clean_text(value: Any) -> str:
    text = str(value or "")
    return text.replace("Ã¢â‚¬â€¹", "").replace("â€‹", "").replace("\u200b", "").strip()


def _fmt_compact(value: Any, digits: int = 2) -> str:
    num = float(value or 0)
    abs_num = abs(num)
    if abs_num >= 1_000_000_000:
        return f"{num / 1_000_000_000:.{digits}f}B"
    if abs_num >= 1_000_000:
        return f"{num / 1_000_000:.{digits}f}M"
    if abs_num >= 1_000:
        return f"{num / 1_000:.{digits}f}K"
    return f"{num:.0f}"


def _fmt_pct(value: Any) -> str:
    return f"{float(value or 0):.2f}%"


def _fmt_money_compact(value: Any, digits: int = 2) -> str:
    return f"₦{_fmt_compact(value, digits)}"


def _rate(fulfilled: float, total: float) -> float:
    return (fulfilled / total * 100) if total else 0.0


def _trend_color(trend_pct: float | None) -> RGBColor:
    if trend_pct is None:
        return SECONDARY_TEXT
    if trend_pct > 0:
        return POSITIVE
    if trend_pct < 0:
        return NEGATIVE
    return SECONDARY_TEXT


def _pct_change(current: Any, previous: Any) -> float | None:
    current_val = float(current or 0)
    previous_val = float(previous or 0)
    if previous_val == 0:
        return None
    return ((current_val - previous_val) / previous_val) * 100


def _parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    formats = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _fmt_date(value: str) -> str:
    dt = _parse_datetime(value)
    return dt.strftime("%d %b %Y") if dt else value


def _set_slide_bg(slide: Any) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = BG_COLOR
    strip = slide.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.RECTANGLE, Inches(0.0), Inches(0.0), Inches(0.18), Inches(7.5)
    )
    strip.fill.solid()
    strip.fill.fore_color.rgb = ACCENT
    strip.line.fill.background()


def _add_period_pill(slide: Any, text: str) -> None:
    # Designer version does not use the period pill badge.
    return


def _add_title(slide: Any, title: str, subtitle: str = "") -> None:
    title_box = slide.shapes.add_textbox(Inches(0.667), Inches(0.667), Inches(7.5), Inches(0.32))
    title_tf = title_box.text_frame
    title_tf.clear()
    p = title_tf.paragraphs[0]
    p.text = title
    p.font.name = "Airbnb Cereal App ExtraBold"
    p.font.size = Pt(17.1)
    p.font.bold = True
    p.font.color.rgb = PRIMARY_TEXT
    p.alignment = PP_ALIGN.LEFT

    if subtitle:
        sub_box = slide.shapes.add_textbox(Inches(0.667), Inches(0.97), Inches(10.5), Inches(0.32))
        sub_tf = sub_box.text_frame
        sub_tf.clear()
        sp = sub_tf.paragraphs[0]
        sp.text = subtitle
        sp.font.name = BODY_FONT
        sp.font.size = Pt(10.69)
        sp.font.color.rgb = SECONDARY_TEXT
        sp.alignment = PP_ALIGN.LEFT


def _add_cover_slide(
    prs: Presentation,
    report_name: str,
    generated_at: str,
    last_week: Tuple[str, str],
    week_before: Tuple[str, str],
) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(slide)

    title_box = slide.shapes.add_textbox(Inches(0.7), Inches(2.2), Inches(11.8), Inches(1.0))
    title_tf = title_box.text_frame
    title_tf.clear()
    title_p = title_tf.paragraphs[0]
    title_p.text = "Business KPI Performance Review"
    title_p.alignment = PP_ALIGN.LEFT
    title_p.font.name = COVER_FONT
    title_p.font.size = Pt(34.2)
    title_p.font.bold = True
    title_p.font.color.rgb = PRIMARY_TEXT

    period_box = slide.shapes.add_textbox(Inches(0.7), Inches(3.3), Inches(12.0), Inches(2.0))
    tf = period_box.text_frame
    tf.clear()

    lines = [
        "Last Week vs Week Before",
        f"Report: {_clean_text(report_name)}",
        f"Last Week: {_fmt_date(last_week[0])} - {_fmt_date(last_week[1])}",
        f"Week Before: {_fmt_date(week_before[0])} - {_fmt_date(week_before[1])}",
        f"Generated on: {_fmt_date(generated_at)}",
    ]

    for idx, line in enumerate(lines):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.text = line
        p.alignment = PP_ALIGN.LEFT
        p.line_spacing = 1.4
        p.font.name = COVER_FONT
        p.font.size = Pt(12.8)
        p.font.bold = True if idx == 0 else False
        p.font.color.rgb = PRIMARY_TEXT if idx == 0 else SECONDARY_TEXT

    footer = slide.shapes.add_textbox(Inches(9.33), Inches(6.85), Inches(4.0), Inches(0.3))
    ff = footer.text_frame
    ff.clear()
    fp = ff.paragraphs[0]
    fp.text = "Prepared by Automations"
    fp.alignment = PP_ALIGN.RIGHT
    fp.font.name = BODY_FONT
    fp.font.size = Pt(7.13)
    fp.font.color.rgb = SECONDARY_TEXT


def _add_agenda_slide(prs: Presentation) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(slide)
    _add_title(slide, "Agenda")

    agenda = [
        "Executive Summary & Key Signals",
        "Weekly Health",
        "           Transactions, Fulfillment, and Failures",
        "Daily Performance",
        "           Peak-to-Least Day Analysis",
        "Service Mix & Revenue Concentration",
        "Top Utilities and Top Merchant Performance",
    ]
    box = slide.shapes.add_textbox(Inches(3.25), Inches(0.95), Inches(6.83), Inches(4.9))
    tf = box.text_frame
    tf.clear()
    for idx, item in enumerate(agenda):
        is_sub_line = "           " in item
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.text = item
        p.font.name = BODY_FONT
        p.font.size = Pt(12.83 if not is_sub_line else 8.55)
        p.font.bold = not is_sub_line
        p.font.color.rgb = PRIMARY_TEXT
        p.alignment = PP_ALIGN.LEFT
        p.line_spacing = 1.35
        p.space_after = Pt(10 if not is_sub_line else 5)


def _add_section_divider(prs: Presentation, title: str, subtitle: str) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(slide)
    title_box = slide.shapes.add_textbox(Inches(0.667), Inches(2.323), Inches(6.25), Inches(0.6))
    tf = title_box.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    p.text = title
    p.font.name = BODY_FONT
    p.font.size = Pt(34.2)
    p.font.bold = True
    p.font.color.rgb = PRIMARY_TEXT
    p.alignment = PP_ALIGN.LEFT

    sub_box = slide.shapes.add_textbox(Inches(0.667), Inches(3.055), Inches(6.25), Inches(0.35))
    stf = sub_box.text_frame
    stf.clear()
    sp = stf.paragraphs[0]
    sp.text = subtitle
    sp.font.name = BODY_FONT
    sp.font.size = Pt(12.83)
    sp.font.color.rgb = SECONDARY_TEXT
    sp.alignment = PP_ALIGN.LEFT


def _add_overlay_box(slide: Any, title: str, lines: List[str], x: float, y: float, w: float, h: float) -> None:
    box = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    box.fill.solid()
    box.fill.fore_color.rgb = _hex_to_rgb("FFFFFF")
    box.line.color.rgb = MUTED
    tf = box.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    p.text = title
    p.font.name = BODY_FONT
    p.font.size = Pt(12)
    p.font.bold = True
    p.font.color.rgb = PRIMARY_TEXT
    for line in lines:
        lp = tf.add_paragraph()
        lp.text = line
        lp.font.name = BODY_FONT
        lp.font.size = Pt(10)
        lp.font.color.rgb = SECONDARY_TEXT


def _add_kpi_card(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    label: str,
    last_week_value: Any,
    week_before_value: Any,
    trend_pct: float | None,
    is_currency: bool = False,
) -> None:
    shape = slide.shapes.add_shape(1, Inches(x), Inches(y), Inches(w), Inches(h))
    fill = shape.fill
    fill.solid()
    fill.fore_color.rgb = _hex_to_rgb("FFFFFF")
    shape.line.color.rgb = _hex_to_rgb("EAEAEA")

    tf = shape.text_frame
    tf.clear()

    p0 = tf.paragraphs[0]
    p0.text = label
    p0.alignment = PP_ALIGN.LEFT
    p0.font.name = BODY_FONT
    p0.font.size = Pt(11)
    p0.font.bold = True
    p0.font.color.rgb = SECONDARY_TEXT
    p0.space_after = Pt(6)

    p1 = tf.add_paragraph()
    p1.text = _fmt_money_compact(last_week_value) if is_currency else _fmt_compact(last_week_value)
    p1.alignment = PP_ALIGN.LEFT
    p1.font.name = BODY_FONT
    p1.font.size = Pt(18)
    p1.font.bold = True
    p1.font.color.rgb = PRIMARY_TEXT
    p1.space_after = Pt(7)

    p2 = tf.add_paragraph()
    week_before_text = _fmt_money_compact(week_before_value) if is_currency else _fmt_compact(week_before_value)
    p2.text = f"Week Before: {week_before_text}"
    p2.alignment = PP_ALIGN.LEFT
    p2.font.name = BODY_FONT
    p2.font.size = Pt(10)
    p2.font.color.rgb = SECONDARY_TEXT
    p2.space_after = Pt(7)

    p3 = tf.add_paragraph()
    p3.text = f"Trend: {trend_pct:+.2f}%" if trend_pct is not None else "Trend: N/A"
    p3.alignment = PP_ALIGN.LEFT
    p3.font.name = BODY_FONT
    p3.font.size = Pt(10)
    p3.font.bold = True
    p3.font.color.rgb = _trend_color(trend_pct)


def _style_chart(chart: Any, show_legend: bool = True) -> None:
    chart.has_legend = show_legend
    if show_legend and chart.legend:
        chart.legend.font.name = BODY_FONT
        chart.legend.font.size = Pt(10)
    chart.category_axis.tick_labels.font.name = BODY_FONT
    chart.category_axis.tick_labels.font.size = Pt(10)
    chart.value_axis.tick_labels.font.name = BODY_FONT
    chart.value_axis.tick_labels.font.size = Pt(10)
    if chart.value_axis.has_major_gridlines:
        chart.value_axis.major_gridlines.format.line.color.rgb = _hex_to_rgb("EDEDED")


def _daily_order_lines(daily: List[Dict[str, Any]], limit: int = 7) -> List[str]:
    lines: List[str] = []
    for idx, item in enumerate(daily[:limit], start=1):
        lines.append(
            f"{idx}. {_clean_text(item.get('day_name'))} ({_fmt_date(str(item.get('day', '')))}) | "
            + f"total={_fmt_compact(item.get('total_transactions', 0))}, "
            + f"fulfilled={_fmt_compact(item.get('total_fulfilled', 0))}, "
            + f"failed={_fmt_compact(item.get('total_failed', 0))}, "
            + f"fulfilled={_fmt_pct(item.get('fulfilled_percentage', 0))}"
        )
    return lines


@activity.defn
async def generate_kpi_presentation(
    report_name: str,
    timestamp: str,
    date_range: Dict[str, Tuple[str, str]],
    business_parameters: Dict[str, Any],
) -> Dict[str, Any]:
    """Generate chart-driven KPI presentation from business parameters."""
    ppt_output_dir = os.getenv("WEEKLY_REPORT_PPT_OUTPUT_DIR") or os.getenv(
        "NEWSLETTER_PPT_OUTPUT_DIR", "generated_reports"
    )
    output_dir = Path(ppt_output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    last_week = date_range.get("recent_week", ("", ""))
    week_before = date_range.get("previous_week", ("", ""))
    subtitle = (
        f"Last Week: {_fmt_date(last_week[0])} - {_fmt_date(last_week[1])} | "
        + f"Week Before: {_fmt_date(week_before[0])} - {_fmt_date(week_before[1])}"
    )
    period_pill = "Last Week vs Week Before"

    _add_cover_slide(prs, report_name, timestamp, last_week, week_before)
    _add_agenda_slide(prs)
    _add_section_divider(prs, "Performance Overview", "Core KPI's, health, and daily execution trends")

    # Slide 3: Executive summary
    s1 = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(s1)
    _add_title(s1, "Executive Summary", subtitle)
    _add_period_pill(s1, period_pill)

    metric_specs = [
        ("TOTAL_FUNDING", "Total Funding", True),
        ("TOTAL_REVERSALS", "Total Reversals", True),
        ("TOTAL_TRANSACTION_AMOUNT", "Total Transaction Amount", True),
        ("TOTAL_TRANSACTION_COUNT", "Total Transaction Count", False),
        ("TOTAL_COMMISSIONS_EARNED", "Total Commissions Earned", True),
    ]
    x = 0.4
    for key, label, is_currency in metric_specs:
        m = business_parameters.get(key, {})
        recent_val = m.get("recent", 0)
        previous_val = m.get("previous", 0)
        _add_kpi_card(
            s1,
            x,
            1.6,
            2.5,
            2.0,
            label,
            recent_val,
            previous_val,
            _pct_change(recent_val, previous_val),
            is_currency=is_currency,
        )
        x += 2.58

    weekly_totals = business_parameters.get("WEEKLY_TX_TOTALS", {})
    total_last_week = float(weekly_totals.get("total_transactions", {}).get("recent", 0) or 0)
    fulfilled_last_week = float(weekly_totals.get("total_fulfilled", {}).get("recent", 0) or 0)
    failed_last_week = float(weekly_totals.get("total_failed", {}).get("recent", 0) or 0)
    total_week_before = float(weekly_totals.get("total_transactions", {}).get("previous", 0) or 0)
    fulfilled_week_before = float(weekly_totals.get("total_fulfilled", {}).get("previous", 0) or 0)
    failed_week_before = float(weekly_totals.get("total_failed", {}).get("previous", 0) or 0)

    insights = s1.shapes.add_textbox(Inches(0.5), Inches(4.35), Inches(12.2), Inches(2.55))
    tf = insights.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    p.text = "Key Signals"
    p.font.name = BODY_FONT
    p.font.size = Pt(16)
    p.font.bold = True
    p.font.color.rgb = PRIMARY_TEXT

    signals = [
        f"Failed transactions: {_fmt_compact(failed_last_week)} vs {_fmt_compact(failed_week_before)}.",
        f"Fulfillment rate: {_fmt_pct(_rate(fulfilled_last_week, total_last_week))} vs {_fmt_pct(_rate(fulfilled_week_before, total_week_before))}.",
        f"Last Week total transactions: {_fmt_compact(total_last_week)}.",
    ]
    for line in signals:
        pp = tf.add_paragraph()
        pp.text = line
        pp.font.name = BODY_FONT
        pp.font.size = Pt(12)
        pp.font.color.rgb = SECONDARY_TEXT

    # Slide 4: Weekly health
    s2 = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(s2)
    _add_title(s2, "Weekly Health (Last week vs Week Before)")
    _add_period_pill(s2, period_pill)
    last_week_pie = CategoryChartData()
    last_week_pie.categories = ["Fulfilled", "Failed"]
    last_week_pie.add_series("Last Week", (fulfilled_last_week, failed_last_week))
    last_week_chart = s2.shapes.add_chart(
        XL_CHART_TYPE.PIE, Inches(1.2), Inches(1.7), Inches(5.0), Inches(4.0), last_week_pie
    ).chart
    last_week_chart.has_legend = False
    if len(last_week_chart.series) >= 1:
        last_series = last_week_chart.series[0]
        if len(last_series.points) >= 2:
            last_series.points[0].format.fill.solid()
            last_series.points[0].format.fill.fore_color.rgb = POSITIVE
            last_series.points[1].format.fill.solid()
            last_series.points[1].format.fill.fore_color.rgb = NEGATIVE
        last_series.has_data_labels = True
        last_series.data_labels.show_category_name = True
        last_series.data_labels.show_percentage = True
        last_series.data_labels.show_value = False
        last_series.data_labels.font.name = BODY_FONT
        last_series.data_labels.font.size = Pt(10)

    week_before_pie = CategoryChartData()
    week_before_pie.categories = ["Fulfilled", "Failed"]
    week_before_pie.add_series("Week Before", (fulfilled_week_before, failed_week_before))
    week_before_chart = s2.shapes.add_chart(
        XL_CHART_TYPE.PIE, Inches(7.05), Inches(1.7), Inches(5.0), Inches(4.0), week_before_pie
    ).chart
    week_before_chart.has_legend = False
    if len(week_before_chart.series) >= 1:
        before_series = week_before_chart.series[0]
        if len(before_series.points) >= 2:
            before_series.points[0].format.fill.solid()
            before_series.points[0].format.fill.fore_color.rgb = POSITIVE
            before_series.points[1].format.fill.solid()
            before_series.points[1].format.fill.fore_color.rgb = NEGATIVE
        before_series.has_data_labels = True
        before_series.data_labels.show_category_name = True
        before_series.data_labels.show_percentage = True
        before_series.data_labels.show_value = False
        before_series.data_labels.font.name = BODY_FONT
        before_series.data_labels.font.size = Pt(10)

    lw_title = s2.shapes.add_textbox(Inches(2.6), Inches(1.18), Inches(2.0), Inches(0.25))
    lw_tf = lw_title.text_frame
    lw_tf.clear()
    lw_p = lw_tf.paragraphs[0]
    lw_p.text = "Last Week"
    lw_p.font.name = BODY_FONT
    lw_p.font.size = Pt(11)
    lw_p.font.bold = True
    lw_p.font.color.rgb = PRIMARY_TEXT

    wb_title = s2.shapes.add_textbox(Inches(8.55), Inches(1.18), Inches(2.0), Inches(0.25))
    wb_tf = wb_title.text_frame
    wb_tf.clear()
    wb_p = wb_tf.paragraphs[0]
    wb_p.text = "Week Before"
    wb_p.font.name = BODY_FONT
    wb_p.font.size = Pt(11)
    wb_p.font.bold = True
    wb_p.font.color.rgb = PRIMARY_TEXT

    rate_box = s2.shapes.add_textbox(Inches(0.95), Inches(6.2), Inches(5.5), Inches(1.1))
    rtf = rate_box.text_frame
    rtf.clear()
    rtf.word_wrap = True
    rp = rtf.paragraphs[0]
    rp.text = "Fulfillment Rate"
    rp.font.name = BODY_FONT
    rp.font.size = Pt(12)
    rp.font.bold = True
    rp.font.color.rgb = PRIMARY_TEXT
    rp.space_after = Pt(6)
    for txt in [
        f"Last Week:\n{_fmt_pct(_rate(fulfilled_last_week, total_last_week))}",
        f"Week Before:\n{_fmt_pct(_rate(fulfilled_week_before, total_week_before))}",
    ]:
        p2 = rtf.add_paragraph()
        p2.text = txt
        p2.font.name = BODY_FONT
        p2.font.size = Pt(9)
        p2.font.color.rgb = SECONDARY_TEXT
        p2.space_after = Pt(5)

    compact_box = s2.shapes.add_shape(
        MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE, Inches(6.6), Inches(6.0), Inches(6.0), Inches(1.3)
    )
    compact_box.fill.solid()
    compact_box.fill.fore_color.rgb = _hex_to_rgb("FFFFFF")
    compact_box.line.color.rgb = MUTED
    ctf = compact_box.text_frame
    ctf.clear()
    ctf.word_wrap = True
    cp = ctf.paragraphs[0]
    cp.text = "Compact Values"
    cp.font.name = BODY_FONT
    cp.font.size = Pt(12)
    cp.font.bold = True
    cp.font.color.rgb = PRIMARY_TEXT
    cp.space_after = Pt(4)

    for line in [
        f"Total:\n{_fmt_compact(total_last_week)} vs {_fmt_compact(total_week_before)}",
        f"Fulfilled:\n{_fmt_compact(fulfilled_last_week)} vs {_fmt_compact(fulfilled_week_before)}",
        f"Failed:\n{_fmt_compact(failed_last_week)} vs {_fmt_compact(failed_week_before)}",
    ]:
        lp = ctf.add_paragraph()
        lp.text = line
        lp.font.name = BODY_FONT
        lp.font.size = Pt(8.5)
        lp.font.color.rgb = SECONDARY_TEXT
        lp.space_after = Pt(3)

    # Slide 5: Daily ranking chart
    daily = business_parameters.get("DAILY_TX_RANKING", {})
    last_week_daily = daily.get("recent", [])[:7]
    week_before_daily = daily.get("previous", [])[:7]
    s3 = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(s3)
    _add_title(s3, "Weekly Health (Last week vs Week Before)")
    _add_period_pill(s3, period_pill)
    daily_data = CategoryChartData()
    categories = [_clean_text(d.get("day_name", d.get("day", ""))) for d in last_week_daily]
    daily_data.categories = categories
    # Ensure Last Week appears before Week Before in the chart/legend order.
    daily_data.add_series("Last Week Total", [float(d.get("total_transactions", 0) or 0) for d in last_week_daily])
    matched_prev = {str(d.get("day_name", "")): float(d.get("total_transactions", 0) or 0) for d in week_before_daily}
    daily_data.add_series("Week Before Total", [matched_prev.get(c, 0.0) for c in categories])
    dchart = s3.shapes.add_chart(
        XL_CHART_TYPE.BAR_CLUSTERED, Inches(0.6), Inches(1.4), Inches(7.4), Inches(4.9), daily_data
    ).chart
    _style_chart(dchart, show_legend=True)
    if dchart.legend is not None:
        dchart.legend.position = XL_LEGEND_POSITION.TOP
    if len(dchart.series) >= 2:
        dchart.series[0].format.fill.solid()
        dchart.series[0].format.fill.fore_color.rgb = ACCENT
        dchart.series[1].format.fill.solid()
        dchart.series[1].format.fill.fore_color.rgb = WEEK_BEFORE_BAR
        for series in dchart.series:
            series.has_data_labels = True
            series.data_labels.show_value = True
            series.data_labels.font.name = BODY_FONT
            series.data_labels.font.size = Pt(8)

    detail_box = s3.shapes.add_textbox(Inches(8.2), Inches(1.4), Inches(4.8), Inches(5.3))
    dtf = detail_box.text_frame
    dtf.clear()
    dtf.word_wrap = True
    dp = dtf.paragraphs[0]
    dp.text = "Last Week Day Detail"
    dp.font.name = BODY_FONT
    dp.font.size = Pt(18)
    dp.font.bold = True
    dp.font.color.rgb = PRIMARY_TEXT
    dp.line_spacing = 1.0
    for line in _daily_order_lines(last_week_daily, limit=7):
        px = dtf.add_paragraph()
        px.text = line
        px.font.name = BODY_FONT
        px.font.size = Pt(12)
        px.font.color.rgb = SECONDARY_TEXT
        px.line_spacing = 1.0
        px.space_after = Pt(6)

    # Slide 6: Service mix
    _add_section_divider(prs, "Mix & Concentration", "Service and utility concentration snapshot")
    s4 = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(s4)
    _add_title(s4, "Service Mix (Last week vs Week Before)")
    _add_period_pill(s4, period_pill)
    services = business_parameters.get("TOP_SERVICE", {})
    last_week_services = services.get("recent", [])
    week_before_services = services.get("previous", [])
    prev_by_name = {str(s.get("service", "")): float(s.get("totalAmount", 0) or 0) for s in week_before_services}
    top_services = last_week_services[:6]
    if not top_services:
        no_data = s4.shapes.add_textbox(Inches(0.8), Inches(2.0), Inches(8.0), Inches(1.0))
        ntf = no_data.text_frame
        ntf.clear()
        np = ntf.paragraphs[0]
        np.text = "No service data available."
        np.font.name = BODY_FONT
        np.font.size = Pt(14)
        np.font.color.rgb = SECONDARY_TEXT
    else:
        # One chart per service (amount-based comparison) in a 3x2 grid.
        chart_w = 3.95
        chart_h = 2.05
        # Center the 3-column chart grid on the slide.
        x_positions = [0.75, 4.85, 8.95]
        y_positions = [1.5, 4.05]

        for idx, svc in enumerate(top_services):
            service_name = str(svc.get("service", "N/A"))
            last_amt = float(svc.get("totalAmount", 0) or 0)
            prev_amt = float(prev_by_name.get(service_name, 0.0) or 0)

            col = idx % 3
            row = idx // 3
            chart_x = x_positions[col]
            chart_y = y_positions[row]

            header = s4.shapes.add_textbox(Inches(chart_x), Inches(chart_y - 0.24), Inches(chart_w), Inches(0.22))
            htf = header.text_frame
            htf.clear()
            hp = htf.paragraphs[0]
            hp.text = f"{service_name}: {_fmt_money_compact(last_amt)} vs {_fmt_money_compact(prev_amt)}"
            hp.font.name = BODY_FONT
            hp.font.size = Pt(12)
            hp.font.bold = True
            hp.font.color.rgb = PRIMARY_TEXT

            service_chart_data = CategoryChartData()
            service_chart_data.categories = ["Last Week", "Week Before"]
            service_chart_data.add_series("Amount", (last_amt, prev_amt))
            chart = s4.shapes.add_chart(
                XL_CHART_TYPE.COLUMN_CLUSTERED,
                Inches(chart_x),
                Inches(chart_y),
                Inches(chart_w),
                Inches(chart_h),
                service_chart_data,
            ).chart
            _style_chart(chart, show_legend=False)
            if chart.value_axis.has_major_gridlines:
                chart.value_axis.major_gridlines.format.line.color.rgb = _hex_to_rgb("F3F3F3")
            if len(chart.series) >= 1:
                chart.series[0].format.fill.solid()
                chart.series[0].format.fill.fore_color.rgb = ACCENT
                # Differentiate bars: Last Week vs Week Before
                if len(chart.series[0].points) >= 2:
                    chart.series[0].points[0].format.fill.solid()
                    chart.series[0].points[0].format.fill.fore_color.rgb = ACCENT
                    chart.series[0].points[1].format.fill.solid()
                    chart.series[0].points[1].format.fill.fore_color.rgb = WEEK_BEFORE_BAR
                chart.series[0].has_data_labels = True
                chart.series[0].data_labels.show_value = True
                chart.series[0].data_labels.number_format_is_linked = False
                chart.series[0].data_labels.number_format = (
                    '[>=1000000000]"\\u20A6"0.00,,,"B";[>=1000000]"\\u20A6"0.00,,"M";[>=1000]"\\u20A6"0.00,"K";"\\u20A6"0'
                )
                chart.series[0].data_labels.font.name = BODY_FONT
                chart.series[0].data_labels.font.size = Pt(7.5)

    # Slide 7: Top utils
    s5 = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(s5)
    _add_title(s5, "Top Utilities (Top 5)")
    _add_period_pill(s5, period_pill)
    top_utils = business_parameters.get("TOP_UTILS", {})
    last_week_utils = top_utils.get("recent", [])[:5]
    week_before_utils = top_utils.get("previous", [])[:5]
    utils_names = [str(u.get("util", "")) for u in last_week_utils]
    prev_utils_map = {str(u.get("util", "")): float(u.get("totalAmount", 0) or 0) for u in week_before_utils}
    util_data = CategoryChartData()
    util_data.categories = utils_names
    # Ensure Last Week appears before Week Before in the chart/legend order.
    util_data.add_series("Last Week Amount", [float(u.get("totalAmount", 0) or 0) for u in last_week_utils])
    util_data.add_series("Week Before Amount", [prev_utils_map.get(name, 0.0) for name in utils_names])
    util_chart = s5.shapes.add_chart(
        XL_CHART_TYPE.BAR_CLUSTERED, Inches(0.8), Inches(1.5), Inches(8.8), Inches(4.7), util_data
    ).chart
    _style_chart(util_chart, show_legend=True)
    if len(util_chart.series) >= 2:
        util_chart.series[0].format.fill.solid()
        util_chart.series[0].format.fill.fore_color.rgb = ACCENT
        util_chart.series[1].format.fill.solid()
        util_chart.series[1].format.fill.fore_color.rgb = WEEK_BEFORE_BAR
        for series in util_chart.series:
            series.has_data_labels = True
            series.data_labels.show_value = True
            series.data_labels.font.name = BODY_FONT
            series.data_labels.font.size = Pt(8)
    _add_overlay_box(
        s5,
        "Top Utility Values",
        [
            *[
                f"{name}: {_fmt_money_compact(float(last_amt or 0))} vs {_fmt_money_compact(float(prev_utils_map.get(name, 0.0)))}"
                for name, last_amt in [
                    (str(u.get("util", "")), u.get("totalAmount", 0)) for u in last_week_utils[:3]
                ]
            ]
        ],
        9.8,
        1.6,
        3.2,
        2.4,
    )

    # Slide 8: Top merchants table
    s6 = prs.slides.add_slide(prs.slide_layouts[6])
    _set_slide_bg(s6)
    _add_title(s6, "Top Merchants (Top 5)")
    _add_period_pill(s6, period_pill)
    last_week_merchants = business_parameters.get("TOP_MERCHANTS", {}).get("recent", [])[:5]
    week_before_merchants = business_parameters.get("TOP_MERCHANTS", {}).get("previous", [])[:5]
    prev_merchant_map = {
        str(m.get("merchant_id", "")): float(m.get("totalAmount", 0) or 0) for m in week_before_merchants
    }
    table = s6.shapes.add_table(6, 5, Inches(0.6), Inches(1.5), Inches(12.1), Inches(4.9)).table
    headers = ["Merchant", "Last Week", "Week Before", "Delta %", "Commission"]
    light_orange = _hex_to_rgb("E27A5C")
    light_gray = _hex_to_rgb("CFCFCF")
    for c, h in enumerate(headers):
        cell = table.cell(0, c)
        cell.text = h
        cell.text_frame.paragraphs[0].font.name = BODY_FONT
        cell.text_frame.paragraphs[0].font.bold = True
        cell.text_frame.paragraphs[0].font.color.rgb = PRIMARY_TEXT
        cell.fill.solid()
        cell.fill.fore_color.rgb = light_orange if c % 2 == 0 else light_gray

    for idx, merchant in enumerate(last_week_merchants, start=1):
        mid = str(merchant.get("merchant_id", ""))
        recent_amt = float(merchant.get("totalAmount", 0) or 0)
        previous_amt = prev_merchant_map.get(mid, 0.0)
        delta = ((recent_amt - previous_amt) / previous_amt * 100) if previous_amt else 0.0
        # Alternate row colors: #CFCFCF and lighter #DB4718
        row_fill = light_gray if idx % 2 == 1 else light_orange
        row = [
            f"{_clean_text(merchant.get('business_name', 'N/A'))}",
            _fmt_money_compact(recent_amt),
            _fmt_money_compact(previous_amt),
            f"{delta:+.2f}%",
            _fmt_money_compact(merchant.get("totalCommission", 0)),
        ]
        for col, value in enumerate(row):
            cell = table.cell(idx, col)
            cell.text = value
            cell.fill.solid()
            cell.fill.fore_color.rgb = row_fill
            cell.text_frame.paragraphs[0].font.name = BODY_FONT
            cell.text_frame.paragraphs[0].font.size = Pt(10)
            cell.text_frame.paragraphs[0].font.color.rgb = SECONDARY_TEXT

    safe_report = re.sub(r"[^A-Za-z0-9_-]+", "_", report_name).strip("_") or "report"
    generated_name = f"{safe_report}_{timestamp.replace(':', '-').replace('T', '_')}.pptx"
    output_path = output_dir / generated_name
    prs.save(str(output_path))

    s3_uri = None
    # S3 upload disabled; keep local file only.
    # try:
    #     s3_uri = _upload_ppt_to_s3(output_path, generated_name, timestamp)
    #     if s3_uri:
    #         logger.info("Uploaded weekly report to S3: %s", s3_uri)
    # except Exception as e:
    #     logger.error("Failed to upload weekly report to S3: %s", e)
    #     raise

    return {
        "presentation_path": s3_uri or str(output_path),
        "local_presentation_path": str(output_path),
        "s3_presentation_path": s3_uri,
        "slide_count": len(prs.slides),
        "layout": "16:9",
    }
