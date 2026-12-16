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
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN, MSO_VERTICAL_ANCHOR
from pptx.oxml.ns import qn
from lxml import etree
from datetime import datetime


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


class SlideCreator:
    __LOGO_LEFT = 8.25
    __LOGO_TOP = 0.22
    __MARGIN_LEFT = 0.8
    __ACCENT_COLOR = RGBColor(219, 71, 24)
    __TEXT_PRIMARY = RGBColor(37, 37, 37)
    __TEXT_SECONDARY = RGBColor(92, 92, 92)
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

    def customize_template_cover(
        self,
        reporting_period: str,
        slide_count: int,
        metric_count: int,
        chart_count: int,
    ) -> None:
        if len(self.prs.slides) == 0:
            return

        slide = self.prs.slides[0]
        now = datetime.now()
        white = RGBColor(255, 255, 255)

        # WEEKLY REPORT — single line, 12pt
        self._set_shape_text_by_name(slide, "TextBox 7", "WEEKLY REPORT", white)
        self._set_shape_font_by_name(slide, "TextBox 7", size=12, bold=False, color=white)

        # Accelerate Growth Analytics — single line (no \v breaks), 36pt bold
        # Clear the multi-line shape and replace with flat single-line text
        for shape in slide.shapes:
            if getattr(shape, "name", "") == "TextBox 8":
                if getattr(shape, "has_text_frame", False):
                    tf = shape.text_frame
                    tf.clear()
                    p = tf.paragraphs[0]
                    run = p.add_run()
                    run.text = "Accelerate Growth Analytics"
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
        self._set_shape_text(slide, "Week of March 10 –16, 2026", reporting_period)
        self._set_shape_text(
            slide,
            "This report covers the key growth , acquisition, revenue, and retention metrics – Comparing this week vs last week",
            "This report covers the key growth , acquisition, revenue, and retention metrics – Comparing this week vs last week",
            white,
        )
        self._set_shape_text(slide, "3/16/2026", f"{now.month}/{now.day}/{now.year}")

        black = RGBColor(0, 0, 0)
        self._set_shape_text_by_name(slide, "TextBox 27", str(slide_count), self.__ACCENT_COLOR)
        self._set_shape_text_by_name(slide, "TextBox 29", f"{metric_count}+", self.__ACCENT_COLOR)
        self._set_shape_text_by_name(slide, "TextBox 31", str(chart_count), self.__ACCENT_COLOR)
        self._set_shape_text_by_name(slide, "TextBox 28", "Slides", black)
        self._set_shape_text_by_name(slide, "TextBox 30", "Metrics", black)
        self._set_shape_text_by_name(slide, "TextBox 32", "Charts", black)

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
        p.font.color.rgb = self.__ACCENT_COLOR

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

    # ------------------------------------------------
    # KPI CARDS
    # ------------------------------------------------

    def add_metrics(
        self,
        slide,
        metrics: dict[str, str],
        left: float = 0.7,
        top: float = 2.8,
        card_width: float = 2.7,
        card_height: float = 1.4,
        gap: float = 0.35,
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

            shape.line.color.rgb = RGBColor(228, 228, 228)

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
            p.font.size = Pt(11)
            p.font.bold = True
            p.font.color.rgb = self.__TEXT_SECONDARY
            p.alignment = PP_ALIGN.CENTER

            p2 = tf.add_paragraph()
            p2.text = main_value
            p2.font.size = Pt(26)
            p2.font.bold = True
            p2.font.color.rgb = self.__TEXT_PRIMARY
            p2.alignment = PP_ALIGN.CENTER

            if change:
                p3 = tf.add_paragraph()
                p3.text = f"{arrow} {change}"
                p3.font.size = Pt(12)
                p3.font.bold = True
                p3.font.color.rgb = color
                p3.alignment = PP_ALIGN.CENTER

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

        left, top, width, height = 0.5, 2.0, 9.0, 4.0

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
            chart.series[0].format.fill.fore_color.rgb = self.__SERIES_SECONDARY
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

    # ------------------------------------------------
    # PIE CHART
    # ------------------------------------------------

    def add_pie_chart(self, slide, chart_data: ChartData):

        chart_data_obj = CategoryChartData()
        chart_data_obj.categories = chart_data.categories

        if chart_data.series:
            chart_data_obj.add_series(
                chart_data.series[0].get('name', ''),
                chart_data.series[0]['values']
            )

        left, top, width, height = 2.0, 2.0, 6.5, 3.5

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
        plot.has_data_labels = True

        data_labels = plot.data_labels
        data_labels.show_percentage = True
        data_labels.show_category_name = True
        data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
        data_labels.font.size = Pt(14)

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

    # ------------------------------------------------
    # LINE CHART
    # ------------------------------------------------

    def add_line_chart(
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

        left, top, width, height = 0.5, 2.0, 9.0, 3.0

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

        plot = chart.plots[0]
        plot.has_data_labels = True
        plot.data_labels.show_value = True
        plot.data_labels.font.size = Pt(9)

        if len(chart.series) >= 1:
            chart.series[0].format.line.color.rgb = self.__SERIES_SECONDARY
            chart.series[0].format.line.width = Pt(2.2)
        if len(chart.series) >= 2:
            chart.series[1].format.line.color.rgb = self.__ACCENT_COLOR
            chart.series[1].format.line.width = Pt(2.8)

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

    def add_table_chart(self, slide, table_data: TableData):

        rows = 1 + len(table_data.rows)
        cols = len(table_data.headers)

        table_shape = slide.shapes.add_table(
            rows,
            cols,
            Inches(0.5),
            Inches(2.0),
            Inches(9.0),
            Inches(3.5)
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

        for r, row_data in enumerate(table_data.rows, start=1):
            for c, value in enumerate(row_data):

                cell = table.cell(r, c)
                cell.text = str(value)

                p = cell.text_frame.paragraphs[0]
                p.font.size = Pt(12)