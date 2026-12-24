"""Make tables-and-figures.pdf, the invented fixture for tests/test_layout.py.

Run once with: uv run --with reportlab python tests/fixtures/make_tables_pdf.py
Every name and number in it is made up.
"""

from pathlib import Path

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HARVEST = [
    ["Crop", "2009", "2012", "2015"],
    ["Rye", "4,204", "8,825", "9,961"],
    ["Barley", "1,718", "1,308", "5,509"],
    ["Teff", "2,507", "7,835", "6,140"],
]
RAIN = [
    ["Valley", "Spring", "Autumn"],
    ["Ashdown", "112", "87"],
    ["Merrow", "64", "131"],
    ["Pelling", "98", "45"],
]
WATER = {"Barley": 62, "Teff": 35, "Spelt": 48, "Oats": 71}


def build(path: Path) -> None:
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    story = [
        Paragraph("Chapter 1: Notes from the fields", styles["Heading1"]),
        Paragraph(
            "The growers kept careful records through every season, noting rain, frost and"
            " the small changes in soil that decide a harvest. The table below gives the"
            " harvest of three crops in three years.",
            body,
        ),
        Paragraph("Table 1. Harvest in tonnes by crop and year", styles["Italic"]),
    ]
    ruled = Table(HARVEST)
    ruled.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    story += [ruled, Spacer(1, 10)]
    story.append(Paragraph("As Figure 1 shows, oats needed the most water.", body))
    story.append(PageBreak())
    story.append(Paragraph("Table 2. Rain in millimetres by valley and season", styles["Italic"]))
    plain = Table(RAIN)
    plain.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.black)]))
    story += [plain, Spacer(1, 16)]
    chart = Drawing(260, 150)
    bars = VerticalBarChart()
    bars.x, bars.y, bars.width, bars.height = 30, 20, 220, 110
    bars.data = [list(WATER.values())]
    bars.categoryAxis.categoryNames = list(WATER)
    bars.valueAxis.valueMin = 0
    chart.add(bars)
    story += [chart, Paragraph("Figure 1. Water used per hectare, by crop", styles["Italic"])]
    SimpleDocTemplate(str(path), pagesize=A5).build(story)


if __name__ == "__main__":
    build(Path(__file__).with_name("tables-and-figures.pdf"))
