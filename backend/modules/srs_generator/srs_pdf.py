"""Paginated SRS export using the same content as the website (sections, lists and tables)."""
import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from modules.srs_generator.srs_document import build_srs

PURPLE = colors.HexColor("#65449b")


def generate_srs_pdf(project):
    data = build_srs(project)
    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Entry", fontName="Helvetica", fontSize=9.5, leading=14, spaceAfter=7,
                              splitLongWords=True))
    styles.add(ParagraphStyle(name="Note", parent=styles["Entry"], textColor=colors.HexColor("#6e667d"),
                              fontName="Helvetica-Oblique"))
    styles.add(ParagraphStyle(name="Cell", fontName="Helvetica", fontSize=7.8, leading=10, splitLongWords=True))
    styles.add(ParagraphStyle(name="HeadCell", parent=styles["Cell"], fontName="Helvetica-Bold", textColor=colors.white))
    styles["Heading2"].textColor = PURPLE
    styles["Heading2"].spaceBefore = 16
    styles["Heading2"].keepWithNext = True

    def para(text, style):
        return Paragraph(escape(str(text)).replace("\n", "<br/>"), style)

    width = A4[0] - 96
    story = [para(data["name"], styles["Title"]),
             para("Software Requirements Specification", styles["Heading1"]),
             para(f"Jinie | Revision {data['revision']} | Structure: IEEE 830 / ISO/IEC/IEEE 29148", styles["Normal"]),
             Spacer(1, 14)]
    for section in data["sections"]:
        story.append(para(section["title"], styles["Heading2"]))
        if section["note"]:
            story.append(para(section["note"], styles["Note"]))
        for entry in section["entries"]:
            story.append(para(entry, styles["Entry"]))
        table = section.get("table")
        if table:
            headers = table["headers"]
            lengths = [max([len(str(h))] + [min(len(str(r[i])), 120) for r in table["rows"]]) + 4 for i, h in enumerate(headers)]
            total = sum(lengths)
            col_widths = [width * n / total for n in lengths]
            rows = [[para(h, styles["HeadCell"]) for h in headers]]
            rows += [[para(c, styles["Cell"]) for c in row] for row in table["rows"]]
            grid = Table(rows, colWidths=col_widths, repeatRows=1)
            grid.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), PURPLE),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9cfe6")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8f5fc")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            story += [grid, Spacer(1, 8)]

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#6e667d"))
        canvas.drawString(48, 28, f"{data['name']} | Software Requirements Specification")
        canvas.drawRightString(A4[0] - 48, 28, f"Page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=42, bottomMargin=48,
                      title=data["name"] + " - SRS", author="Jinie").build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
