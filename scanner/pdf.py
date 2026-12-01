"""PDF export of a compliance report (ReportLab)."""
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INDIGO = colors.HexColor("#1a1a1a")
STATUS_COLORS = {
    "pass": colors.HexColor("#1a1a1a"), "fail": colors.HexColor("#1a1a1a"),
    "review": colors.HexColor("#6b6860"), "na": colors.HexColor("#9b978e"),
}
STATUS_LABEL = {"pass": "PASS", "fail": "FAIL", "review": "NEEDS REVIEW", "na": "N/A"}
OVERALL_LABEL = {"compliant": "COMPLIANT", "non_compliant": "NON-COMPLIANT", "needs_review": "NEEDS REVIEW"}
OVERALL_COLOR = {"compliant": STATUS_COLORS["pass"], "non_compliant": STATUS_COLORS["fail"],
                 "needs_review": STATUS_COLORS["review"]}


def _t(s):
    """Escape and make text safe for the built-in Latin-1 PDF fonts."""
    s = (s or "").replace("₹", "Rs.").replace("…", "...")
    s = s.encode("latin-1", "replace").decode("latin-1")
    return escape(s)


def build_report_pdf(report):
    scan = report.scan
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Compliance Report {report.reference}", author="LM Checker")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=19, alignment=0, textColor=colors.HexColor("#1a1a1a"), spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12.5, textColor=INDIGO, spaceBefore=10, spaceAfter=4)
    body = ParagraphStyle("body", parent=ss["BodyText"], fontSize=9, leading=12)
    small = ParagraphStyle("small", parent=body, fontSize=7.8, leading=10, textColor=colors.HexColor("#55524b"))
    mono = ParagraphStyle("mono", parent=body, fontName="Courier", fontSize=7.8, leading=10)

    story = [
        Paragraph("Legal Metrology Compliance Report", h1),
        Paragraph("Legal Metrology (Packaged Commodities) Rules, 2011 – declaration checklist", small),
        HRFlowable(width="100%", color=INDIGO, thickness=1.2, spaceBefore=4, spaceAfter=8),
    ]

    meta = [
        ["Report reference", report.reference, "Generated", timezone.localtime(timezone.now()).strftime("%d %b %Y, %H:%M")],
        ["Product / scan", _t(scan.title), "Category", _t(scan.get_category_display())],
        ["Analyzed by", _t(scan.user.get_full_name() or scan.user.get_username()), "Analyzed on",
         timezone.localtime(report.created_at).strftime("%d %b %Y, %H:%M")],
        ["Imported product", "Yes" if report.imported else "No", "Wholesale pack", "Claimed" if report.wholesale else "No"],
        ["Text source", "Verified by user" if report.text_verified else f"OCR (confidence {report.ocr_confidence:.0f}%)",
         "Ruleset", _t(report.ruleset_version)],
    ]
    mt = Table([[Paragraph(f"<b>{_t(str(c))}</b>" if i % 2 == 0 else _t(str(c)), body) for i, c in enumerate(row)] for row in meta],
               colWidths=[32 * mm, 56 * mm, 28 * mm, 58 * mm])
    mt.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1eee7")),
                            ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f1eee7")),
                            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cfcac0")),
                            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story += [mt, Spacer(1, 8)]

    # summary banner
    banner = Table([[
        Paragraph(f"<font size=22 color='white'><b>{report.score:.0f}%</b></font><br/><font size=8 color='white'>Compliance score</font>", body),
        Paragraph(f"<font size=14 color='white'><b>{OVERALL_LABEL.get(report.overall, report.overall)}</b></font><br/>"
                  f"<font size=8.5 color='white'>{report.pass_count} passed · {report.fail_count} failed · "
                  f"{report.review_count} need review · {report.na_count} not applicable</font>", body),
    ]], colWidths=[40 * mm, 134 * mm])
    banner.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), OVERALL_COLOR.get(report.overall, INDIGO)),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 8),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 10)]))
    story += [banner, Paragraph("Compliance checklist", h2)]

    rows = [[Paragraph("<b>Requirement</b>", body), Paragraph("<b>Status</b>", body),
             Paragraph("<b>Finding &amp; suggestion</b>", body)]]
    styles = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6e2d9")),
              ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cfcac0")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
              ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    for i, r in enumerate(report.results.all(), start=1):
        finding = f"<b>{_t(r.found_value)}</b><br/>" if r.found_value else ""
        finding += _t(r.reason)
        if r.suggestion:
            finding += f"<br/><i>Suggestion: {_t(r.suggestion)}</i>"
        rows.append([
            Paragraph(f"<b>{_t(r.title)}</b><br/><font size=7 color='#6b6860'>{r.category.title()} · {_t(r.reference)}</font>", body),
            Paragraph(f"<font color='white'><b>{STATUS_LABEL[r.status]}</b></font>", small),
            Paragraph(finding, body)])
        styles.append(("BACKGROUND", (1, i), (1, i), STATUS_COLORS[r.status]))
    ct = Table(rows, colWidths=[52 * mm, 22 * mm, 100 * mm], repeatRows=1)
    ct.setStyle(TableStyle(styles))
    story.append(ct)

    story.append(Paragraph("Text analyzed", h2))
    text = (report.analyzed_text or "(no text)")[:3500]
    story.append(Paragraph(_t(text).replace("\n", "<br/>"), mono))

    story += [Spacer(1, 10), HRFlowable(width="100%", color=colors.HexColor("#cfcac0")),
              Paragraph("<b>Disclaimer.</b> This report is generated automatically from OCR/user-supplied text and is a "
                        "decision-support aid, not legal advice or an official determination. Items marked NEEDS REVIEW "
                        "could not be decided automatically. Visual requirements (e.g. numeral height, prominence, "
                        "language, placement) are not assessed. Verify against the current Legal Metrology (Packaged "
                        "Commodities) Rules, 2011 as amended before taking any compliance decision.", small)]

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#6b6860"))
        canvas.drawString(16 * mm, 9 * mm, f"LM Checker · {report.reference}")
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"Page {d.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
