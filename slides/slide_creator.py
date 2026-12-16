from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from typing import Protocol
from dataclasses import dataclass
from pathlib import Path
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import (
    XL_CHART_TYPE,
    XL_LEGEND_POSITION,
    XL_LABEL_POSITION,
    XL_TICK_LABEL_POSITION
)
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN, MSO_VERTICAL_ANCHOR
from pptx.oxml.ns import qn
from lxml import etree
from datetime import datetime, timedelta
import re


class Logo(Protocol):
    image_path: str
    width: float | None
    height: float | None


class Header(Protocol):
    title: str
    subtitle: str | None
    logo: Logo | None
    show_date: bool


class ChartData(Protocol):
    categories: list[str]
    series: list[dict[str, list[float | int]]]


class TableData(Protocol):
    headers: list[str]
    rows: list[list[str | int | float]]


@dataclass
class LogoData(Logo):
    image_path: str
    width: float | None = None
    height: float | None = None


@dataclass
class HeaderData(Header):
    title: str
    subtitle: str | None = None
    logo: Logo | None = None
    show_date: bool = False


@dataclass
class ChartDataData(ChartData):
    categories: list[str]
    series: list[dict[str, list[float | int]]]


@dataclass
class TableDataData(TableData):
    headers: list[str]
    rows: list[list[str | int | float]]


@dataclass(frozen=True)
class CoverKpiCardData:
    label: str
    value: str
    change_only: bool = False


class SlideCreator:
    __LOGO_LEFT = 8.25
    __LOGO_TOP = 0.22
    __MARGIN_LEFT = 0.8
    __ACCENT_COLOR = RGBColor(219, 71, 24)
    __TEXT_PRIMARY = RGBColor(37, 37, 37)
    __TEXT_SECONDARY = RGBColor(92, 92, 92)
    __SERIES_LAST_WEEK = RGBColor(166, 166, 166)
    __SERIES_SECONDARY = RGBColor(248, 173, 141)

    @classmethod
    def create_presentation_with_template_cover(
        cls,
        template_name: str = "Presentation1.pptx",
    ) -> Presentation:
        project_root = Path(__file__).resolve().parent.parent
        template_path = project_root / template_name
        if template_path.exists():
            prs = Presentation(str(template_path))
            # Keep only the first (cover) slide; properly drop all extra template slides
            slide_id_list = prs.slides._sldIdLst
            while len(prs.slides) > 1:
                # Get the rId of the second slide and drop the relationship + the XML element
                sldId_elem = slide_id_list[1]
                rId = sldId_elem.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                prs.part.drop_rel(rId)
                slide_id_list.remove(sldId_elem)
            return prs
        return Presentation()

    def __init__(self, presentation: Presentation):
        self.prs = presentation
        project_root = Path(__file__).resolve().parent.parent
        self._default_logo_path = project_root / "Accelerate Logo.png"
        self._default_background_path = project_root / "Property 1=White Fill.png"

    def _set_shape_text(self, slide, match_text: str, new_text: str, color: RGBColor | None = None) -> None:
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            current_text = "\n".join(p.text for p in shape.text_frame.paragraphs).strip()
            if current_text == match_text:
                text_frame = shape.text_frame
                text_frame.clear()
                text_frame.text = new_text
                if color is not None:
                    for paragraph in text_frame.paragraphs:
                        paragraph.font.color.rgb = color
                return

    def _set_shape_text_by_name(self, slide, shape_name: str, new_text: str, color: RGBColor | None = None) -> None:
        for shape in slide.shapes:
            if getattr(shape, "name", "") != shape_name:
                continue
            if not getattr(shape, "has_text_frame", False):
                return
            text_frame = shape.text_frame
            text_frame.clear()
            text_frame.text = new_text
            if color is not None:
                for paragraph in text_frame.paragraphs:
                    paragraph.font.color.rgb = color
            return

    def _set_shape_font_by_name(
        self,
        slide,
        shape_name: str,
        size: float | None = None,
        bold: bool | None = None,
        color: RGBColor | None = None,
    ) -> None:
        for shape in slide.shapes:
            if getattr(shape, "name", "") != shape_name:
                continue
            if not getattr(shape, "has_text_frame", False):
                return
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    if size is not None:
                        run.font.size = Pt(size)
                    if bold is not None:
                        run.font.bold = bold
                    if color is not None:
                        run.font.color.rgb = color
                # Also set at paragraph level so it applies even with no runs
                if size is not None:
                    paragraph.font.size = Pt(size)
                if bold is not None:
                    paragraph.font.bold = bold
                if color is not None:
                    paragraph.font.color.rgb = color
            return

    def _remove_shape_by_name(self, slide, shape_name: str) -> None:
        for shape in list(slide.shapes):
            if getattr(shape, "name", "") != shape_name:
                continue
            sp = shape._element
            sp.getparent().remove(sp)
            return

    def customize_template_cover(
        self,
        reporting_period: str | None = None,
        reporting_period_subtitle: str | None = None,
        sales_count_last_week: str = "",
        new_users_last_vs_this_week: str = "",
        sales_growth_percent: str = "",
        kpi_cards: list[CoverKpiCardData] | None = None,
        brand_title: str = "Accelerate Growth Analytics",
    ) -> None:
        if len(self.prs.slides) == 0:
            return

        slide = self.prs.slides[0]
        now = datetime.now()
        white = RGBColor(255, 255, 255)

        # WEEKLY REPORT — single line, 12pt
        self._set_shape_text_by_name(slide, "TextBox 7", "WEEKLY REPORT", white)
        self._set_shape_font_by_name(slide, "TextBox 7", size=12, bold=False, color=white)

        # Brand title — single line (no \v breaks), 36pt bold
        # Clear the multi-line shape and replace with flat single-line text
        for shape in slide.shapes:
            if getattr(shape, "name", "") == "TextBox 8":
                if getattr(shape, "has_text_frame", False):
                    tf = shape.text_frame
                    tf.clear()
                    p = tf.paragraphs[0]
                    run = p.add_run()
                    run.text = brand_title
                    run.font.size = Pt(36)
                    run.font.bold = True
                    run.font.color.rgb = white
                    # Push TextBox 8 down slightly to add visible space below TextBox 7
                    shape.top = Inches(2.75)
                break
        self._set_shape_text(
            slide,
            "Weekly Growth Performance Report",
            "Weekly Growth Performance Report",
            white,
        )
        resolved_reporting_period = reporting_period
        if resolved_reporting_period is None and reporting_period_subtitle:
            resolved_reporting_period = self._extract_reporting_period(reporting_period_subtitle)
        if resolved_reporting_period is None:
            resolved_reporting_period = self._current_week_reporting_period()

        self._set_shape_text(slide, "Week of March 10 –16, 2026", resolved_reporting_period)
        cover_summary_text = (
            "This report covers the key growth , acquisition, revenue, and retention metrics – "
            "Comparing this week vs last week"
        )
        cover_summary_color = RGBColor(0, 0, 0)
        summary_updated = False

        # Prefer the exact template textbox to preserve placement.
        for shape in slide.shapes:
            if getattr(shape, "name", "") != "TextBox 24":
                continue
            if not getattr(shape, "has_text_frame", False):
                break

            tf = shape.text_frame
            if not tf.paragraphs:
                tf.text = cover_summary_text
            else:
                tf.paragraphs[0].text = cover_summary_text
            tf.word_wrap = True

            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT
            p.font.size = Pt(12)
            p.font.bold = False
            p.font.color.rgb = cover_summary_color
            summary_updated = True
            break

        if not summary_updated:
            # Fallback: place the same sentence at the template geometry of TextBox 24.
            summary_box = slide.shapes.add_textbox(
                Inches(6.6667),
                Inches(3.4667),
                Inches(6.2800),
                Inches(0.6396),
            )
            tf = summary_box.text_frame
            tf.clear()
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = cover_summary_text
            p.alignment = PP_ALIGN.LEFT
            p.font.size = Pt(12)
            p.font.bold = False
            p.font.color.rgb = cover_summary_color
        self._set_shape_text(slide, "3/16/2026", f"{now.month}/{now.day}/{now.year}")

        def _set_cover_kpi(shape_name: str, value_text: str, change_only: bool = False) -> None:
            for shape in slide.shapes:
                if getattr(shape, "name", "") != shape_name:
                    continue
                if not getattr(shape, "has_text_frame", False):
                    return

                tf = shape.text_frame
                tf.clear()
                tf.word_wrap = True
                tf.vertical_anchor = MSO_VERTICAL_ANCHOR.MIDDLE

                if change_only:
                    change_text = value_text.strip()
                    arrow = ""
                    color = RGBColor(80, 80, 80)
                    if change_text.startswith("+"):
                        arrow = "▲"
                        color = RGBColor(0, 150, 0)
                    elif change_text.startswith("-"):
                        arrow = "▼"
                        color = RGBColor(200, 0, 0)

                    p = tf.paragraphs[0]
                    tf.word_wrap = False
                    p.text = f"{arrow}{change_text}" if arrow else change_text
                    p.alignment = PP_ALIGN.CENTER
                    p.font.size = Pt(20)
                    p.font.bold = True
                    p.font.color.rgb = color
                    return

                main_value = value_text
                change = ""
                parts = value_text.split()
                if len(parts) >= 2:
                    main_value = parts[0]
                    change = parts[1]

                p1 = tf.paragraphs[0]
                p1.text = main_value
                p1.alignment = PP_ALIGN.CENTER
                p1.font.size = Pt(20)
                p1.font.bold = True
                p1.font.color.rgb = self.__ACCENT_COLOR

                if change:
                    arrow = ""
                    color = RGBColor(80, 80, 80)
                    if change.startswith("+"):
                        arrow = "▲"
                        color = RGBColor(0, 150, 0)
                    elif change.startswith("-"):
                        arrow = "▼"
                        color = RGBColor(200, 0, 0)

                    p2 = tf.add_paragraph()
                    tf.word_wrap = False
                    p2.text = f"{arrow}{change}" if arrow else change
                    p2.alignment = PP_ALIGN.CENTER
                    p2.font.size = Pt(12)
                    p2.font.bold = True
                    p2.font.color.rgb = color
                return

        black = RGBColor(0, 0, 0)
        default_cards = [
            CoverKpiCardData(label="Increase in Sales Count", value=sales_count_last_week),
            CoverKpiCardData(label="New Users", value=new_users_last_vs_this_week),
            CoverKpiCardData(label="Growth in Sales from Last Week", value=sales_growth_percent, change_only=True),
        ]
        cards = kpi_cards if kpi_cards is not None else default_cards

        # Template cover contains exactly 3 KPI slots.
        slot_shape_names = [
            ("TextBox 27", "TextBox 28"),
            ("TextBox 29", "TextBox 30"),
            ("TextBox 31", "TextBox 32"),
        ]

        if len(cards) == 0:
            for background_shape in [
                "Rectangle: Rounded Corners 15",
                "Rectangle: Rounded Corners 16",
                "Rectangle: Rounded Corners 17",
            ]:
                self._remove_shape_by_name(slide, background_shape)
            for value_shape, label_shape in slot_shape_names:
                self._remove_shape_by_name(slide, value_shape)
                self._remove_shape_by_name(slide, label_shape)
            return

        for idx, (value_shape, label_shape) in enumerate(slot_shape_names):
            if idx < len(cards):
                card = cards[idx]
                _set_cover_kpi(value_shape, card.value, change_only=card.change_only)
                self._set_shape_text_by_name(slide, label_shape, card.label, black)
                self._set_shape_font_by_name(slide, label_shape, size=10, bold=False, color=black)
            else:
                # Clear unused slots when caller provides fewer cards (e.g. 2-card covers).
                self._set_shape_text_by_name(slide, value_shape, "")
                self._set_shape_text_by_name(slide, label_shape, "")

    @staticmethod
    def _extract_reporting_period(subtitle: str) -> str:
        match = re.search(
            r"(\d{2}\s\w{3}\s\d{4})\sto\s(\d{2}\s\w{3}\s\d{4})",
            subtitle,
        )
        if not match:
            return SlideCreator._current_week_reporting_period()

        start_text, end_text = match.groups()
        start_date = datetime.strptime(start_text, "%d %b %Y")
        end_date = datetime.strptime(end_text, "%d %b %Y")
        return f"Week of {start_date:%B %d} – {end_date:%d, %Y}"

    @staticmethod
    def _current_week_reporting_period() -> str:
        now = datetime.now()
        week_start = now - timedelta(days=now.weekday())
        week_end = week_start + timedelta(days=6)
        return f"Week of {week_start:%B %d} – {week_end:%d, %Y}"

    def create_cover_slide(self, title: str, subtitle: str | None = None):

        slide = self.prs.slides.add_slide(self.prs.slide_layouts[6])

        if self._default_background_path.exists():
            slide.shapes.add_picture(
                str(self._default_background_path),
                0,
                0,
                width=self.prs.slide_width,
                height=self.prs.slide_height,
            )
        else:
            background = slide.background
            fill = background.fill
            fill.solid()
            fill.fore_color.rgb = RGBColor(255, 255, 255)

        top_bar = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            0,
            0,
            self.prs.slide_width,
            Inches(0.2),
        )
        top_bar.fill.solid()
        top_bar.fill.fore_color.rgb = self.__ACCENT_COLOR
        top_bar.line.fill.background()

        if self._default_logo_path.exists():
            self.add_logo(
                slide,
                str(self._default_logo_path),
                left=4.0,
                top=0.65,
                width=2.1,
                height=0.68,
            )

        title_box = slide.shapes.add_textbox(
            Inches(1.0),
            Inches(2.1),
            Inches(8.0),
            Inches(1.3),
        )
        tf = title_box.text_frame
        tf.text = title
        tf.vertical_anchor = MSO_VERTICAL_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        p.font.bold = True
        p.font.size = Pt(44)
        p.font.color.rgb = self.__ACCENT_COLOR

        if subtitle:
            subtitle_box = slide.shapes.add_textbox(
                Inches(1.2),
                Inches(3.55),
                Inches(7.6),
                Inches(0.7),
            )
            stf = subtitle_box.text_frame
            stf.text = subtitle
            sp = stf.paragraphs[0]
            sp.alignment = PP_ALIGN.CENTER
            sp.font.size = Pt(16)
            sp.font.color.rgb = self.__TEXT_SECONDARY

        date_box = slide.shapes.add_textbox(
            Inches(3.3),
            Inches(4.35),
            Inches(3.4),
            Inches(0.45),
        )
        dtf = date_box.text_frame
        dtf.text = datetime.now().strftime("%d %B %Y")
        dp = dtf.paragraphs[0]
        dp.alignment = PP_ALIGN.CENTER
        dp.font.size = Pt(12)
        dp.font.color.rgb = self.__ACCENT_COLOR

        return slide

    def create_slide(self, header: Header):

        slide = self.prs.slides.add_slide(self.prs.slide_layouts[6])

        if self._default_background_path.exists():
            slide.shapes.add_picture(
                str(self._default_background_path),
                0,
                0,
                width=self.prs.slide_width,
                height=self.prs.slide_height,
            )
        else:
            background = slide.background
            fill = background.fill
            fill.solid()
            fill.fore_color.rgb = RGBColor(255, 255, 255)

        # Thin top edge bar (matches Rectangle 33 in template)
        top_bar = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            Inches(0.035),
            Inches(-0.011),
            Inches(13.298),
            Inches(0.052),
        )
        top_bar.fill.solid()
        top_bar.fill.fore_color.rgb = self.__ACCENT_COLOR
        top_bar.line.fill.background()

        # Bottom footer bar (matches Rectangle 5 in template)
        footer_bar = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            Inches(0.024),
            Inches(7.289),
            Inches(13.303),
            Inches(0.211),
        )
        footer_bar.fill.solid()
        footer_bar.fill.fore_color.rgb = self.__ACCENT_COLOR
        footer_bar.line.fill.background()

        # "ACCELERATE" bottom-left footer label
        acc_box = slide.shapes.add_textbox(
            Inches(0.014), Inches(7.302), Inches(2.333), Inches(0.192)
        )
        acc_tf = acc_box.text_frame
        acc_tf.text = "ACCELERATE"
        acc_p = acc_tf.paragraphs[0]
        acc_p.font.size = Pt(9)
        acc_p.font.bold = True
        acc_p.font.color.rgb = RGBColor(255, 255, 255)

        # "Weekly Growth Analytics" bottom-right footer label
        wga_box = slide.shapes.add_textbox(
            Inches(10.599), Inches(7.259), Inches(1.822), Inches(0.269)
        )
        wga_tf = wga_box.text_frame
        wga_tf.text = "Weekly Growth Analytics"
        wga_p = wga_tf.paragraphs[0]
        wga_p.font.size = Pt(8)
        wga_p.font.color.rgb = RGBColor(255, 255, 255)

        if header.logo:
            self.add_logo(
                slide,
                header.logo.image_path,
                left=11.6092,
                top=0.4770,
                width=header.logo.width if header.logo.width else 1.2586,
                height=header.logo.height if header.logo.height else 0.3333,
            )
        elif self._default_logo_path.exists():
            self.add_logo(
                slide,
                str(self._default_logo_path),
                left=11.6092,
                top=0.4770,
                width=1.2586,
                height=0.3333,
            )

        title_box = slide.shapes.add_textbox(
            Inches(0.6), Inches(0.45), Inches(8.2), Inches(0.8)
        )

        tf = title_box.text_frame
        tf.text = header.title

        p = tf.paragraphs[0]
        p.font.size = Pt(31)
        p.font.bold = True
        p.font.color.rgb = RGBColor(0, 0, 0)

        if header.subtitle:
            subtitle_box = slide.shapes.add_textbox(
                Inches(0.6), Inches(1.18), Inches(8.6), Inches(0.45)
            )

            tf = subtitle_box.text_frame
            tf.text = header.subtitle

            p = tf.paragraphs[0]
            p.font.size = Pt(13)
            p.font.color.rgb = self.__TEXT_SECONDARY

        if header.show_date:
            date_box = slide.shapes.add_textbox(
                Inches(0.9167), Inches(6.9514), Inches(3.0), Inches(0.3993)
            )

            tf = date_box.text_frame
            now = datetime.now()
            tf.text = f"{now.month}/{now.day}/{now.year}"

            p = tf.paragraphs[0]
            p.font.size = Pt(12)
            p.alignment = PP_ALIGN.LEFT
            p.font.color.rgb = self.__TEXT_SECONDARY

        divider = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            Inches(0.6),
            Inches(1.72),
            Inches(8.9),
            Inches(0.02),
        )
        divider.fill.solid()
        divider.fill.fore_color.rgb = RGBColor(230, 230, 230)
        divider.line.fill.background()

        return slide

    def add_logo(self, slide, image_path, left, top, width=None, height=None):

        if width is not None and height is not None:
            slide.shapes.add_picture(
                image_path,
                Inches(left),
                Inches(top),
                width=Inches(width),
                height=Inches(height)
            )
        else:
            slide.shapes.add_picture(image_path, Inches(left), Inches(top))

    def create_template_channel_analytics_slide(
        self,
        users_new_channel: str,
        top_channel_growth: str,
        current_most_used_channel: str,
        title: str = "Channel Analytics",
        left_label: str = "Users that Used New Channels",
        middle_label: str = "Top Channel Growth",
        right_label: str = "Current Most Used Channel",
        left_value_show_change_on_next_line: bool = False,
    ):

        slide = self.prs.slides.add_slide(self.prs.slide_layouts[6])

        background = slide.background
        fill = background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor(255, 255, 255)

        top_bar = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            Inches(0.0352),
            Inches(-0.0113),
            Inches(13.2981),
            Inches(0.0519),
        )
        top_bar.fill.solid()
        top_bar.fill.fore_color.rgb = self.__ACCENT_COLOR
        top_bar.line.fill.background()

        footer_bar = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            Inches(0.0127),
            Inches(7.2886),
            Inches(13.3030),
            Inches(0.2114),
        )
        footer_bar.fill.solid()
        footer_bar.fill.fore_color.rgb = self.__ACCENT_COLOR
        footer_bar.line.fill.background()

        if self._default_logo_path.exists():
            self.add_logo(
                slide,
                str(self._default_logo_path),
                left=0.4195,
                top=0.2529,
                width=1.2586,
                height=0.3333,
            )

        date_box = slide.shapes.add_textbox(
            Inches(0.9167), Inches(6.9514), Inches(3.0), Inches(0.3993)
        )
        date_tf = date_box.text_frame
        now = datetime.now()
        date_tf.text = f"{now.month}/{now.day}/{now.year}"
        date_p = date_tf.paragraphs[0]
        date_p.font.size = Pt(12)
        date_p.alignment = PP_ALIGN.LEFT
        date_p.font.color.rgb = self.__TEXT_SECONDARY

        acc_box = slide.shapes.add_textbox(
            Inches(0.0144), Inches(7.3020), Inches(2.3333), Inches(0.1924)
        )
        acc_tf = acc_box.text_frame
        acc_tf.text = "ACCELERATE"
        acc_p = acc_tf.paragraphs[0]
        acc_p.font.size = Pt(10)
        acc_p.font.color.rgb = RGBColor(255, 255, 255)

        wga_box = slide.shapes.add_textbox(
            Inches(10.5987), Inches(7.2590), Inches(1.8218), Inches(0.2693)
        )
        wga_tf = wga_box.text_frame
        wga_tf.text = "Weekly Growth Analytics"
        wga_p = wga_tf.paragraphs[0]
        wga_p.font.size = Pt(10)
        wga_p.font.color.rgb = RGBColor(255, 255, 255)

        weekly_box = slide.shapes.add_textbox(
            Inches(0.4184), Inches(2.1201), Inches(1.5287), Inches(0.3029)
        )
        weekly_tf = weekly_box.text_frame
        weekly_tf.text = "WEEKLY REPORT"
        weekly_p = weekly_tf.paragraphs[0]
        weekly_p.font.size = Pt(12)
        weekly_p.font.color.rgb = RGBColor(0, 0, 0)

        title_box = slide.shapes.add_textbox(
            Inches(4.1121), Inches(2.2724), Inches(6.0632), Inches(0.7742)
        )
        title_tf = title_box.text_frame
        title_tf.text = title
        title_p = title_tf.paragraphs[0]
        title_p.font.size = Pt(40)
        title_p.font.bold = True
        title_p.font.color.rgb = self.__ACCENT_COLOR
        title_p.alignment = PP_ALIGN.CENTER

        mid_bar = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            Inches(0.4025),
            Inches(3.4188),
            Inches(12.5632),
            Inches(0.3069),
        )
        mid_bar.fill.solid()
        mid_bar.fill.fore_color.theme_color = MSO_THEME_COLOR.BACKGROUND_1
        mid_bar.fill.fore_color.brightness = -0.35
        mid_bar.line.fill.background()

        for left, top in [
            (0.7200, 4.6073),
            (4.7718, 4.6073),
            (8.7832, 4.6073),
        ]:
            card = slide.shapes.add_shape(
                MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
                Inches(left),
                Inches(top),
                Inches(3.4995),
                Inches(1.5000),
            )
            card.fill.solid()
            card.fill.fore_color.rgb = RGBColor(255, 255, 255)
            card.line.color.rgb = RGBColor(217, 217, 217)
            card.line.width = Pt(0.5)

        def _label(left: float, top: float, width: float, height: float, text: str):
            box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
            tf = box.text_frame
            tf.word_wrap = True
            tf.text = text
            p = tf.paragraphs[0]
            p.font.size = Pt(12)
            p.font.color.rgb = RGBColor(0, 0, 0)
            p.alignment = PP_ALIGN.CENTER

        def _value(left: float, top: float, width: float, height: float, text: str):
            box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
            tf = box.text_frame
            tf.text = text
            p = tf.paragraphs[0]
            p.font.size = Pt(28)
            p.font.bold = True
            p.font.color.rgb = self.__ACCENT_COLOR
            p.alignment = PP_ALIGN.CENTER

        def _value_with_change_next_line(left: float, top: float, width: float, height: float, text: str):
            box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
            tf = box.text_frame
            tf.clear()

            value_part = text
            change_part = ""
            parts = text.split()
            if len(parts) == 2:
                value_part = parts[0]
                change_part = parts[1]

            p1 = tf.paragraphs[0]
            p1.text = value_part
            p1.font.size = Pt(28)
            p1.font.bold = True
            p1.font.color.rgb = self.__ACCENT_COLOR
            p1.alignment = PP_ALIGN.CENTER

            if change_part:
                arrow = ""
                change_color = RGBColor(80, 80, 80)
                if change_part.startswith("+"):
                    arrow = "▲"
                    change_color = RGBColor(0, 150, 0)
                elif change_part.startswith("-"):
                    arrow = "▼"
                    change_color = RGBColor(200, 0, 0)

                p2 = tf.add_paragraph()
                p2.text = f"{arrow}{change_part}" if arrow else change_part
                p2.font.size = Pt(13)
                p2.font.bold = True
                p2.font.color.rgb = change_color
                p2.alignment = PP_ALIGN.CENTER

        if left_value_show_change_on_next_line:
            _value_with_change_next_line(1.1769, 4.7500, 2.7728, 0.9000, users_new_channel)
        else:
            _value(2.1264, 4.9943, 0.5977, 0.4039, users_new_channel)
        _label(1.1769, 5.6800, 2.7728, 0.4200, left_label)

        _value(5.6101, 5.0769, 1.8206, 0.4039, top_channel_growth)
        _label(5.7065, 5.4882, 1.7270, 0.3029, middle_label)

        _value(10.1576, 4.8819, 0.7976, 0.4039, current_most_used_channel)
        _label(8.9409, 5.4303, 3.1818, 0.3029, right_label)

        return slide

    def create_merchant_analytics_slide(
        self,
        total_approved: int | str,
        total_unapproved: int | str,
        new_approved_this_week: int | str,
        new_unapproved_this_week: int | str,
        title: str = "Merchant Analytics",
        card_overrides: list[tuple[int | str, str]] | None = None,
    ):
        """
        Creates a Merchant Analytics slide matching the visual style of the
        Channel Analytics slide, with 4 KPI cards in a single row:
          1. Total Merchant Approved (inception)
          2. Total Merchant Unapproved (inception)
          3. New Merchants Approved This Week
          4. New Merchants Unapproved This Week
        """
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[6])

        background = slide.background
        fill = background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor(255, 255, 255)

        # Top thin accent bar
        top_bar = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            Inches(0.0352), Inches(-0.0113), Inches(13.2981), Inches(0.0519),
        )
        top_bar.fill.solid()
        top_bar.fill.fore_color.rgb = self.__ACCENT_COLOR
        top_bar.line.fill.background()

        # Bottom footer bar
        footer_bar = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            Inches(0.0127), Inches(7.2886), Inches(13.3030), Inches(0.2114),
        )
        footer_bar.fill.solid()
        footer_bar.fill.fore_color.rgb = self.__ACCENT_COLOR
        footer_bar.line.fill.background()

        if self._default_logo_path.exists():
            self.add_logo(
                slide,
                str(self._default_logo_path),
                left=0.4195, top=0.2529, width=1.2586, height=0.3333,
            )

        # Date bottom-left
        now = datetime.now()
        date_box = slide.shapes.add_textbox(
            Inches(0.9167), Inches(6.9514), Inches(3.0), Inches(0.3993)
        )
        date_tf = date_box.text_frame
        date_tf.text = f"{now.month}/{now.day}/{now.year}"
        date_p = date_tf.paragraphs[0]
        date_p.font.size = Pt(12)
        date_p.alignment = PP_ALIGN.LEFT
        date_p.font.color.rgb = self.__TEXT_SECONDARY

        # Footer labels
        acc_box = slide.shapes.add_textbox(
            Inches(0.0144), Inches(7.3020), Inches(2.3333), Inches(0.1924)
        )
        acc_box.text_frame.text = "ACCELERATE"
        acc_p = acc_box.text_frame.paragraphs[0]
        acc_p.font.size = Pt(10)
        acc_p.font.color.rgb = RGBColor(255, 255, 255)

        wga_box = slide.shapes.add_textbox(
            Inches(10.5987), Inches(7.2590), Inches(1.8218), Inches(0.2693)
        )
        wga_box.text_frame.text = "Weekly Growth Analytics"
        wga_p = wga_box.text_frame.paragraphs[0]
        wga_p.font.size = Pt(10)
        wga_p.font.color.rgb = RGBColor(255, 255, 255)

        # "WEEKLY REPORT" tag
        weekly_box = slide.shapes.add_textbox(
            Inches(0.4184), Inches(2.1201), Inches(1.5287), Inches(0.3029)
        )
        weekly_box.text_frame.text = "WEEKLY REPORT"
        weekly_p = weekly_box.text_frame.paragraphs[0]
        weekly_p.font.size = Pt(12)
        weekly_p.font.color.rgb = RGBColor(0, 0, 0)

        # Main title
        title_box = slide.shapes.add_textbox(
            Inches(3.6121), Inches(2.2724), Inches(7.0632), Inches(0.7742)
        )
        title_box.text_frame.text = title
        title_p = title_box.text_frame.paragraphs[0]
        title_p.font.size = Pt(40)
        title_p.font.bold = True
        title_p.font.color.rgb = self.__ACCENT_COLOR
        title_p.alignment = PP_ALIGN.CENTER

        # Mid divider bar
        mid_bar = slide.shapes.add_shape(
            MSO_AUTO_SHAPE_TYPE.RECTANGLE,
            Inches(0.4025), Inches(3.4188), Inches(12.5632), Inches(0.3069),
        )
        mid_bar.fill.solid()
        mid_bar.fill.fore_color.theme_color = MSO_THEME_COLOR.BACKGROUND_1
        mid_bar.fill.fore_color.brightness = -0.35
        mid_bar.line.fill.background()

        # --- 4 KPI cards ---
        # card width 2.9", gap 0.3", starting from 0.415"
        # x positions: 0.415, 3.615, 6.815, 10.015
        card_configs = card_overrides or [
            (total_approved, "Total Merchant\nApproved"),
            (total_unapproved, "Total Merchant\nUnapproved"),
            (new_approved_this_week, "New Approved\nThis Week"),
            (new_unapproved_this_week, "New Unapproved\nThis Week"),
        ]

        card_width = 2.9
        card_height = 1.8
        card_top = 4.5
        if len(card_configs) == 1:
            left_positions = [5.215]
        elif len(card_configs) == 2:
            left_positions = [3.615, 6.815]
        elif len(card_configs) == 3:
            left_positions = [1.48, 4.68, 7.88]
        else:
            left_positions = [0.415, 3.615, 6.815, 10.015]

        for (value, label), card_left in zip(card_configs, left_positions):
            # Card background
            card = slide.shapes.add_shape(
                MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
                Inches(card_left), Inches(card_top),
                Inches(card_width), Inches(card_height),
            )
            card.fill.solid()
            card.fill.fore_color.rgb = RGBColor(255, 255, 255)
            card.line.color.rgb = RGBColor(217, 217, 217)
            card.line.width = Pt(0.5)

            # Value (supports optional change on next line, e.g. "8,793 +30.0%")
            val_box = slide.shapes.add_textbox(
                Inches(card_left + 0.1), Inches(card_top + 0.2),
                Inches(card_width - 0.2), Inches(0.95),
            )
            val_tf = val_box.text_frame
            metric_text = str(value)
            main_value = metric_text
            change = ""
            parts = metric_text.split()
            if len(parts) >= 2:
                main_value = parts[0]
                change = parts[1]

            p1 = val_tf.paragraphs[0]
            p1.text = main_value
            p1.font.size = Pt(26)
            p1.font.bold = True
            p1.font.color.rgb = self.__ACCENT_COLOR
            p1.alignment = PP_ALIGN.CENTER

            if change:
                arrow = ""
                change_color = RGBColor(80, 80, 80)
                if change.startswith("+"):
                    arrow = "▲"
                    change_color = RGBColor(0, 150, 0)
                elif change.startswith("-"):
                    arrow = "▼"
                    change_color = RGBColor(200, 0, 0)

                p2 = val_tf.add_paragraph()
                p2.text = f"{arrow} {change}" if arrow else change
                p2.font.size = Pt(12)
                p2.font.bold = True
                p2.font.color.rgb = change_color
                p2.alignment = PP_ALIGN.CENTER

            # Label
            lbl_box = slide.shapes.add_textbox(
                Inches(card_left + 0.1), Inches(card_top + 1.2),
                Inches(card_width - 0.2), Inches(0.7),
            )
            lbl_tf = lbl_box.text_frame
            lbl_tf.word_wrap = True
            lbl_tf.text = label
            lbl_p = lbl_tf.paragraphs[0]
            lbl_p.font.size = Pt(12)
            lbl_p.font.color.rgb = RGBColor(0, 0, 0)
            lbl_p.alignment = PP_ALIGN.CENTER

        return slide

    # ------------------------------------------------
    # KPI CARDS
    # ------------------------------------------------

    def add_metrics(
        self,
        slide,
        metrics: dict[str, str],
        left: float = 0.5,
        top: float = 2.0,
        card_width: float = 3.9,
        card_height: float = 2.0,
        gap: float = 0.18,
        cards_per_row: int = 3
    ):

        for idx, (label, value) in enumerate(metrics.items()):

            row = idx // cards_per_row
            col = idx % cards_per_row

            card_left = left + col * (card_width + gap)
            card_top = top + row * (card_height + gap)

            shape = slide.shapes.add_shape(
                MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
                Inches(card_left),
                Inches(card_top),
                Inches(card_width),
                Inches(card_height)
            )

            fill = shape.fill
            fill.solid()
            fill.fore_color.rgb = RGBColor(255, 255, 255)

            # Subtle border to match template
            shape.line.color.rgb = RGBColor(220, 220, 220)
            shape.line.width = Pt(1.0)

            # Add subtle shadow effect
            shadow = shape.shadow
            shadow.inherit = False

            tf = shape.text_frame
            tf.clear()
            tf.vertical_anchor = MSO_VERTICAL_ANCHOR.MIDDLE

            main_value = value
            change = ""
            arrow = ""
            color = RGBColor(80, 80, 80)

            parts = value.split()

            if len(parts) == 2:
                main_value = parts[0]
                change = parts[1]

                if change.startswith("+"):
                    arrow = "▲"
                    color = RGBColor(0, 150, 0)

                elif change.startswith("-"):
                    arrow = "▼"
                    color = RGBColor(200, 0, 0)

            p = tf.paragraphs[0]
            p.text = label
            p.font.size = Pt(12)
            p.font.bold = True
            p.font.color.rgb = self.__TEXT_SECONDARY
            p.alignment = PP_ALIGN.CENTER

            p2 = tf.add_paragraph()
            p2.text = main_value
            p2.font.size = Pt(28)
            p2.font.bold = True
            p2.font.color.rgb = self.__TEXT_PRIMARY
            p2.alignment = PP_ALIGN.CENTER

            if change:
                p3 = tf.add_paragraph()
                p3.text = f"{arrow} {change}"
                p3.font.size = Pt(13)
                p3.font.bold = True
                p3.font.color.rgb = color
                p3.alignment = PP_ALIGN.CENTER

    def add_horizontal_stage_bars(
        self,
        slide,
        title: str,
        stages: list[tuple[str, int]],
        left: float = 0.9,
        top: float = 4.55,
        width: float = 11.4,
        bar_height: float = 0.34,
        row_gap: float = 0.92,
    ):

        title_box = slide.shapes.add_textbox(
            Inches(left),
            Inches(top),
            Inches(width),
            Inches(0.35),
        )
        title_tf = title_box.text_frame
        title_tf.text = title
        title_p = title_tf.paragraphs[0]
        title_p.font.size = Pt(16)
        title_p.font.bold = True
        title_p.font.color.rgb = self.__TEXT_PRIMARY

        max_value = max((value for _, value in stages), default=0)
        label_width = 2.35
        value_width = 0.95
        bar_left = left + label_width
        bar_width = max(width - label_width - value_width - 0.25, 1.0)

        for idx, (label, value) in enumerate(stages):
            row_top = top + 0.62 + idx * row_gap

            label_box = slide.shapes.add_textbox(
                Inches(left),
                Inches(row_top - 0.03),
                Inches(label_width - 0.15),
                Inches(0.3),
            )
            label_tf = label_box.text_frame
            label_tf.text = label
            label_p = label_tf.paragraphs[0]
            label_p.font.size = Pt(13)
            label_p.font.color.rgb = self.__TEXT_PRIMARY

            track = slide.shapes.add_shape(
                MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
                Inches(bar_left),
                Inches(row_top),
                Inches(bar_width),
                Inches(bar_height),
            )
            track.fill.solid()
            track.fill.fore_color.rgb = RGBColor(235, 235, 235)
            track.line.fill.background()

            fill_width = 0.0
            if max_value > 0 and value > 0:
                fill_width = max((value / max_value) * bar_width, 0.18)

            if fill_width > 0:
                fill = slide.shapes.add_shape(
                    MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
                    Inches(bar_left),
                    Inches(row_top),
                    Inches(fill_width),
                    Inches(bar_height),
                )
                fill.fill.solid()
                fill.fill.fore_color.rgb = self.__ACCENT_COLOR
                fill.line.fill.background()

            value_box = slide.shapes.add_textbox(
                Inches(bar_left + bar_width + 0.15),
                Inches(row_top - 0.03),
                Inches(value_width),
                Inches(0.3),
            )
            value_tf = value_box.text_frame
            value_tf.text = f"{value:,}"
            value_p = value_tf.paragraphs[0]
            value_p.font.size = Pt(13)
            value_p.font.bold = True
            value_p.font.color.rgb = self.__TEXT_PRIMARY

    # ------------------------------------------------
    # BAR CHART (WITH OPTIONAL WOW LABELS)
    # ------------------------------------------------

    def add_bar_chart(
        self,
        slide,
        chart_data: ChartData,
        show_wow: bool = False,
        wow_decimals: int = 0
    ):

        chart_data_obj = CategoryChartData()
        chart_data_obj.categories = chart_data.categories

        for serie in chart_data.series:
            chart_data_obj.add_series(serie.get('name', ''), serie['values'])

        left, top, width, height = 0.3966, 1.6206, 12.4770, 5.3278

        chart = slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_CLUSTERED,
            Inches(left),
            Inches(top),
            Inches(width),
            Inches(height),
            chart_data_obj
        ).chart

        chart.chart_style = 2
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.font.size = Pt(10)

        chart.category_axis.tick_labels.font.size = Pt(8)
        chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW

        # Rotate category axis labels -45 degrees to prevent overlap
        cat_ax = chart.category_axis._element
        txPr = cat_ax.find(qn('c:txPr'))
        if txPr is None:
            txPr = etree.SubElement(cat_ax, qn('c:txPr'))
        bodyPr = txPr.find(qn('a:bodyPr'))
        if bodyPr is None:
            bodyPr = etree.SubElement(txPr, qn('a:bodyPr'))
        bodyPr.set('rot', '-2700000')  # -45 degrees (unit: 1/60000th of a degree)

        chart.value_axis.has_major_gridlines = False
        chart.value_axis.tick_labels.font.size = Pt(10)

        plot = chart.plots[0]
        plot.has_data_labels = True
        plot.data_labels.show_value = True
        plot.data_labels.font.size = Pt(9)

        if len(chart.series) >= 1:
            chart.series[0].format.fill.solid()
            chart.series[0].format.fill.fore_color.rgb = self.__SERIES_LAST_WEEK
        if len(chart.series) >= 2:
            chart.series[1].format.fill.solid()
            chart.series[1].format.fill.fore_color.rgb = self.__ACCENT_COLOR

        if show_wow and len(chart_data.series) >= 2:

            last_week = chart_data.series[0]["values"]
            this_week = chart_data.series[1]["values"]

            wow_labels = []

            for lw, tw in zip(last_week, this_week):

                if lw == 0:
                    wow = 0
                else:
                    wow = ((tw - lw) / lw) * 100

                wow_labels.append(f"{wow:+.{wow_decimals}f}%")

            series = chart.series[1]

            for point, label in zip(series.points, wow_labels):

                point.data_label.text_frame.text = label
                point.data_label.position = XL_LABEL_POSITION.OUTSIDE_END
                point.data_label.font.size = Pt(10)

    def add_horizontal_bar_chart(
        self,
        slide,
        chart_data: ChartData,
    ):

        chart_data_obj = CategoryChartData()
        chart_data_obj.categories = chart_data.categories

        for serie in chart_data.series:
            chart_data_obj.add_series(serie.get('name', ''), serie['values'])

        left, top, width, height = 0.55, 1.55, 12.0, 5.45

        chart = slide.shapes.add_chart(
            XL_CHART_TYPE.BAR_CLUSTERED,
            Inches(left),
            Inches(top),
            Inches(width),
            Inches(height),
            chart_data_obj
        ).chart

        chart.chart_style = 2
        chart.has_legend = len(chart_data.series) > 1
        if chart.has_legend:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.font.size = Pt(10)

        chart.category_axis.tick_labels.font.size = Pt(10)
        chart.value_axis.tick_labels.font.size = Pt(10)
        chart.value_axis.has_major_gridlines = False

        plot = chart.plots[0]
        plot.has_data_labels = True
        plot.data_labels.show_value = True
        plot.data_labels.font.size = Pt(10)

        palette = [
            self.__ACCENT_COLOR,
            self.__SERIES_LAST_WEEK,
            self.__SERIES_SECONDARY,
        ]
        for index, series in enumerate(chart.series):
            series.format.fill.solid()
            series.format.fill.fore_color.rgb = palette[index % len(palette)]

    # ------------------------------------------------
    # PIE CHART
    # ------------------------------------------------

    def add_stacked_bar_chart(
        self,
        slide,
        chart_data: ChartData,
    ):

        chart_data_obj = CategoryChartData()
        chart_data_obj.categories = chart_data.categories

        for serie in chart_data.series:
            chart_data_obj.add_series(serie.get('name', ''), serie['values'])

        left, top, width, height = 0.4080, 1.4826, 12.4770, 5.3278

        chart = slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_STACKED,
            Inches(left),
            Inches(top),
            Inches(width),
            Inches(height),
            chart_data_obj
        ).chart

        chart.chart_style = 2
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.font.size = Pt(10)

        chart.category_axis.tick_labels.font.size = Pt(8)
        chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW

        cat_ax = chart.category_axis._element
        txPr = cat_ax.find(qn('c:txPr'))
        if txPr is None:
            txPr = etree.SubElement(cat_ax, qn('c:txPr'))
        bodyPr = txPr.find(qn('a:bodyPr'))
        if bodyPr is None:
            bodyPr = etree.SubElement(txPr, qn('a:bodyPr'))
        bodyPr.set('rot', '-2700000')

        chart.value_axis.has_major_gridlines = False
        chart.value_axis.tick_labels.font.size = Pt(10)

        plot = chart.plots[0]
        plot.has_data_labels = True
        plot.data_labels.show_value = True
        plot.data_labels.font.size = Pt(9)

        palette = [
            self.__SERIES_SECONDARY,
            self.__ACCENT_COLOR,
            RGBColor(253, 204, 183),
            RGBColor(166, 166, 166),
            RGBColor(227, 109, 66),
            RGBColor(120, 120, 120),
        ]
        for idx, series in enumerate(chart.series):
            series.format.fill.solid()
            series.format.fill.fore_color.rgb = palette[idx % len(palette)]

    def add_percent_stacked_bar_chart(
        self,
        slide,
        chart_data: ChartData,
    ):

        if len(chart_data.series) < 2:
            no_data_box = slide.shapes.add_textbox(Inches(0.8), Inches(3.2), Inches(9.5), Inches(0.5))
            no_data_tf = no_data_box.text_frame
            no_data_tf.text = "No signup source data available"
            no_data_p = no_data_tf.paragraphs[0]
            no_data_p.font.size = Pt(14)
            no_data_p.font.color.rgb = self.__TEXT_SECONDARY
            return

        approved_values_raw = list(chart_data.series[0].get("values", []))
        unapproved_values_raw = list(chart_data.series[1].get("values", []))
        category_count = min(len(chart_data.categories), len(approved_values_raw), len(unapproved_values_raw))

        if category_count == 0:
            no_data_box = slide.shapes.add_textbox(Inches(0.8), Inches(3.2), Inches(9.5), Inches(0.5))
            no_data_tf = no_data_box.text_frame
            no_data_tf.text = "No signup source data available"
            no_data_p = no_data_tf.paragraphs[0]
            no_data_p.font.size = Pt(14)
            no_data_p.font.color.rgb = self.__TEXT_SECONDARY
            return

        categories = list(chart_data.categories[:category_count])
        approved_values = [float(v) for v in approved_values_raw[:category_count]]
        unapproved_values = [float(v) for v in unapproved_values_raw[:category_count]]

        chart_data_obj = CategoryChartData()
        chart_data_obj.categories = categories
        chart_data_obj.add_series(chart_data.series[0].get('name', ''), approved_values)
        chart_data_obj.add_series(chart_data.series[1].get('name', ''), unapproved_values)

        left, top, width, height = 0.4080, 1.6206, 12.4770, 5.1898

        chart = slide.shapes.add_chart(
            XL_CHART_TYPE.BAR_STACKED_100,
            Inches(left),
            Inches(top),
            Inches(width),
            Inches(height),
            chart_data_obj
        ).chart

        chart.chart_style = 2
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.font.size = Pt(10)

        chart.category_axis.tick_labels.font.size = Pt(10)
        chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        chart.value_axis.tick_labels.font.size = Pt(10)
        chart.value_axis.has_major_gridlines = False

        plot = chart.plots[0]
        plot.has_data_labels = False

        palette = [
            self.__ACCENT_COLOR,
            self.__SERIES_LAST_WEEK,
        ]
        for idx, series in enumerate(chart.series):
            series.format.fill.solid()
            series.format.fill.fore_color.rgb = palette[idx % len(palette)]

        if len(chart.series) >= 2:
            def _fmt_pct(value: float | int) -> str:
                numeric = float(value)
                if abs(numeric - round(numeric)) < 1e-9:
                    return f"{int(round(numeric))}%"
                return f"{numeric:.1f}%"

            # Label each colored segment with its own percentage.
            for idx, point in enumerate(chart.series[0].points):
                if idx >= len(approved_values):
                    continue
                point.has_data_label = True
                point.data_label.text_frame.text = _fmt_pct(approved_values[idx])
                point.data_label.position = XL_LABEL_POSITION.CENTER
                point.data_label.font.size = Pt(9)
                point.data_label.font.bold = True
                point.data_label.font.color.rgb = RGBColor(255, 255, 255)

            for idx, point in enumerate(chart.series[1].points):
                if idx >= len(unapproved_values):
                    continue
                point.has_data_label = True
                point.data_label.text_frame.text = _fmt_pct(unapproved_values[idx])
                point.data_label.position = XL_LABEL_POSITION.CENTER
                point.data_label.font.size = Pt(9)
                point.data_label.font.bold = True
                point.data_label.font.color.rgb = RGBColor(0, 0, 0)

    def add_channel_analytics_metrics(
        self,
        slide,
        most_used_channel_from_last_week: str,
        channels_with_uptrend: str,
        channel_with_downtrend: str,
    ):

        # Match title geometry/style from template slide 2 (TextBox 14)
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            current_text = "\n".join(p.text for p in shape.text_frame.paragraphs).strip()
            if current_text == "Channel Analytics":
                shape.left = Inches(0.4090)
                shape.top = Inches(0.4743)
                shape.width = Inches(7.8444)
                shape.height = Inches(0.4544)
                p = shape.text_frame.paragraphs[0]
                p.font.size = Pt(21)
                p.font.bold = True
                p.font.color.rgb = RGBColor(0, 0, 0)
                break

        # Weekly report label (TextBox 7)
        weekly_box = slide.shapes.add_textbox(
            Inches(0.4184), Inches(2.1201), Inches(1.5287), Inches(0.3029)
        )
        weekly_tf = weekly_box.text_frame
        weekly_tf.text = "WEEKLY REPORT"
        weekly_p = weekly_tf.paragraphs[0]
        weekly_p.font.size = Pt(12)
        weekly_p.font.color.rgb = self.__TEXT_SECONDARY

        # Rounded metric cards (Rectangles 8, 10, 18)
        for left, top, width, height in [
            (0.5417, 1.8750, 3.9442, 2.3724),
            (4.7385, 2.2491, 3.9482, 3.3311),
            (8.8604, 4.5641, 3.9512, 2.3687),
        ]:
            card = slide.shapes.add_shape(
                MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
                Inches(left),
                Inches(top),
                Inches(width),
                Inches(height),
            )
            card.fill.solid()
            card.fill.fore_color.rgb = RGBColor(255, 255, 255)
            card.line.color.rgb = RGBColor(220, 220, 220)
            card.line.width = Pt(1.0)

        def _add_label(left: float, top: float, width: float, height: float, text: str):
            box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
            tf = box.text_frame
            tf.text = text
            p = tf.paragraphs[0]
            p.font.size = Pt(12)
            p.font.color.rgb = self.__TEXT_SECONDARY
            p.alignment = PP_ALIGN.CENTER

        def _add_value(left: float, top: float, width: float, height: float, text: str):
            box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
            tf = box.text_frame
            tf.text = text
            p = tf.paragraphs[0]
            p.font.size = Pt(28)
            p.font.bold = True
            p.font.color.rgb = self.__ACCENT_COLOR
            p.alignment = PP_ALIGN.CENTER

        _add_label(0.9254, 2.5102, 3.1549, 0.3081, "Most Used Channel from Last Week")
        _add_value(1.5850, 3.2061, 1.8300, 0.5722, most_used_channel_from_last_week)

        _add_label(5.6620, 2.7684, 2.1867, 0.3029, "Channels with Up-Trend")
        _add_value(4.9020, 3.6699, 3.6176, 1.5146, channels_with_uptrend)

        _add_label(9.8403, 5.1730, 2.1397, 0.3029, "Channel with Down-Trend")
        _add_value(10.1702, 5.7375, 1.2530, 0.5722, channel_with_downtrend)

    def add_pie_chart(self, slide, chart_data: ChartData):

        chart_data_obj = CategoryChartData()

        categories = chart_data.categories
        values = []
        if chart_data.series:
            values = list(chart_data.series[0]['values'])

        total = sum(float(v) for v in values) if values else 0.0
        if total > 0:
            legend_categories = [
                f"{category} ({(float(value) / total) * 100:.1f}%)"
                for category, value in zip(categories, values)
            ]
        else:
            legend_categories = categories

        chart_data_obj.categories = legend_categories

        if chart_data.series:
            chart_data_obj.add_series(
                chart_data.series[0].get('name', ''),
                values
            )

        left, top, width, height = 1.6, 1.9, 7.0, 3.9

        chart = slide.shapes.add_chart(
            XL_CHART_TYPE.PIE,
            Inches(left),
            Inches(top),
            Inches(width),
            Inches(height),
            chart_data_obj
        ).chart

        chart.chart_style = 2
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.RIGHT
        chart.legend.font.size = Pt(10)

        plot = chart.plots[0]
        plot.has_data_labels = False

        palette = [
            self.__ACCENT_COLOR,
            self.__SERIES_SECONDARY,
            RGBColor(253, 204, 183),
            RGBColor(166, 166, 166),
            RGBColor(227, 109, 66),
        ]
        if chart.series:
            for idx, point in enumerate(chart.series[0].points):
                point.format.fill.solid()
                point.format.fill.fore_color.rgb = palette[idx % len(palette)]

    def add_donut_chart(
        self,
        slide,
        chart_data: ChartData,
        left: float = 2.7,
        top: float = 3.0,
        width: float = 8.0,
        height: float = 3.8,
    ):

        chart_data_obj = CategoryChartData()
        categories = chart_data.categories
        values = []
        if chart_data.series:
            values = list(chart_data.series[0]['values'])

        total = sum(float(v) for v in values) if values else 0.0
        if total > 0:
            legend_categories = [
                f"{category} ({(float(value) / total) * 100:.1f}%)"
                for category, value in zip(categories, values)
            ]
        else:
            legend_categories = categories

        chart_data_obj.categories = legend_categories
        if chart_data.series:
            chart_data_obj.add_series(chart_data.series[0].get('name', ''), values)

        chart = slide.shapes.add_chart(
            XL_CHART_TYPE.DOUGHNUT,
            Inches(left),
            Inches(top),
            Inches(width),
            Inches(height),
            chart_data_obj,
        ).chart

        chart.chart_style = 2
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.font.size = Pt(11)

        plot = chart.plots[0]
        plot.has_data_labels = False

        if hasattr(plot, "donut_hole_size"):
            plot.donut_hole_size = 60

        palette = [
            RGBColor.from_string("DB4718"),
            RGBColor(166, 166, 166),
        ]
        if chart.series:
            for idx, point in enumerate(chart.series[0].points):
                point.format.fill.solid()
                point.format.fill.fore_color.rgb = palette[idx % len(palette)]

    # ------------------------------------------------
    # LINE CHART
    # ------------------------------------------------

    def add_line_chart(
        self,
        slide,
        chart_data: ChartData,
        show_wow: bool = False,
        wow_decimals: int = 0,
        show_data_labels: bool = True,
        percent_axis: bool = False,
        non_week_line_width: float = 2.0,
        left: float = 0.5,
        top: float = 2.0,
        width: float = 9.0,
        height: float = 3.0,
    ):

        chart_data_obj = CategoryChartData()
        chart_data_obj.categories = chart_data.categories

        for serie in chart_data.series:
            chart_data_obj.add_series(serie.get('name', ''), serie['values'])

        chart = slide.shapes.add_chart(
            XL_CHART_TYPE.LINE,
            Inches(left),
            Inches(top),
            Inches(width),
            Inches(height),
            chart_data_obj
        ).chart

        chart.chart_style = 2
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.font.size = Pt(10)

        chart.category_axis.tick_labels.font.size = Pt(10)
        chart.value_axis.has_major_gridlines = False
        chart.value_axis.tick_labels.font.size = Pt(10)
        if percent_axis:
            chart.value_axis.tick_labels.number_format = '0.0"%"'
            try:
                chart.value_axis.minimum_scale = 0
                chart.value_axis.maximum_scale = 100
                chart.value_axis.major_unit = 20
            except Exception:
                pass

        plot = chart.plots[0]
        plot.has_data_labels = show_data_labels
        if show_data_labels:
            plot.data_labels.show_value = True
            plot.data_labels.font.size = Pt(9)

        first_name = ""
        second_name = ""
        if chart_data.series:
            first_name = str(chart_data.series[0].get("name", "")).strip().lower()
        if len(chart_data.series) >= 2:
            second_name = str(chart_data.series[1].get("name", "")).strip().lower()

        # Apply Last Week/This Week color rule only to comparative WoW charts.
        is_week_comparison = first_name == "last week" and second_name == "this week"

        if is_week_comparison:
            if len(chart.series) >= 1:
                chart.series[0].format.line.color.rgb = self.__SERIES_LAST_WEEK
                chart.series[0].format.line.width = Pt(2.2)
            if len(chart.series) >= 2:
                chart.series[1].format.line.color.rgb = self.__ACCENT_COLOR
                chart.series[1].format.line.width = Pt(2.8)
        else:
            # Projection/multi-series charts: use high-contrast distinct colors.
            palette = [
                RGBColor(0, 114, 178),    # blue
                RGBColor(230, 159, 0),    # orange
                RGBColor(0, 158, 115),    # green
                RGBColor(213, 94, 0),     # vermillion
                RGBColor(204, 121, 167),  # magenta
                RGBColor(86, 180, 233),   # sky blue
                RGBColor(240, 228, 66),   # yellow
                RGBColor(0, 0, 0),        # black
            ]
            for idx, series in enumerate(chart.series):
                series.format.line.color.rgb = palette[idx % len(palette)]
                series.format.line.width = Pt(non_week_line_width)

        if show_wow and len(chart_data.series) >= 2:

            last_week = chart_data.series[0]["values"]
            this_week = chart_data.series[1]["values"]

            wow_labels = []

            for lw, tw in zip(last_week, this_week):

                if lw == 0:
                    wow = 0
                else:
                    wow = ((tw - lw) / lw) * 100

                wow_labels.append(f"{wow:+.{wow_decimals}f}%")

            series = chart.series[1]

            for point, label in zip(series.points, wow_labels):

                point.data_label.text_frame.text = label
                point.data_label.position = XL_LABEL_POSITION.ABOVE
                point.data_label.font.size = Pt(10)

    # ------------------------------------------------
    # TABLE
    # ------------------------------------------------

    def add_table_chart(
        self,
        slide,
        table_data: TableData,
        left: float = 0.5,
        top: float = 2.0,
        width: float = 9.0,
        height: float = 3.5,
        center_text: bool = False,
    ):

        rows = 1 + len(table_data.rows)
        cols = len(table_data.headers)

        table_shape = slide.shapes.add_table(
            rows,
            cols,
            Inches(left),
            Inches(top),
            Inches(width),
            Inches(height)
        )

        table = table_shape.table

        for c, header in enumerate(table_data.headers):

            cell = table.cell(0, c)
            cell.text = str(header)

            cell.fill.solid()
            cell.fill.fore_color.rgb = self.__ACCENT_COLOR

            p = cell.text_frame.paragraphs[0]
            p.font.bold = True
            p.font.size = Pt(12)
            p.font.color.rgb = RGBColor(255, 255, 255)
            if center_text:
                p.alignment = PP_ALIGN.CENTER

        for r, row_data in enumerate(table_data.rows, start=1):
            for c, value in enumerate(row_data):

                cell = table.cell(r, c)
                cell.text = str(value)

                p = cell.text_frame.paragraphs[0]
                p.font.size = Pt(12)
                if center_text:
                    p.alignment = PP_ALIGN.CENTER

    # Backward-compatible alias for older call sites.
    def add_table(
        self,
        slide,
        headers,
        rows,
        left: float = 0.5,
        top: float = 2.0,
        width: float = 9.0,
        height: float = 3.5,
        center_text: bool = False,
    ):
        return self.add_table_chart(
            slide,
            TableDataData(headers=list(headers), rows=list(rows)),
            left=left,
            top=top,
            width=width,
            height=height,
            center_text=center_text,
        )