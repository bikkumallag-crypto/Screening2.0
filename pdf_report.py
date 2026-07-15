"""
pdf_report.py — newturn a company's report_md (and key fields) into a PDF file.
Used by the web app so the Navigator can click and open a real PDF.
"""
import os
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.colors import HexColor
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

ACCENT = HexColor("#1F4E79")
GRAY = HexColor("#595959")
REPORT_DIR = "reports"

def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("H1x", parent=ss["Heading1"], textColor=ACCENT, fontSize=18, spaceAfter=6))
    ss.add(ParagraphStyle("H2x", parent=ss["Heading2"], textColor=ACCENT, fontSize=13, spaceBefore=10, spaceAfter=4))
    ss.add(ParagraphStyle("Bodyx", parent=ss["BodyText"], fontSize=10, leading=15))
    ss.add(ParagraphStyle("Metax", parent=ss["BodyText"], fontSize=9, textColor=GRAY))
    return ss

def generate_pdf(company_id, name, row):
    """row: dict-like with tier, total_score, report_md, etc. Returns the PDF path."""
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, f"{company_id}.pdf")
    ss = _styles()
    doc = SimpleDocTemplate(path, pagesize=letter,
                            topMargin=0.7*inch, bottomMargin=0.7*inch,
                            leftMargin=0.8*inch, rightMargin=0.8*inch)
    story = []
    tier = row.get("tier") or "?"
    story.append(Paragraph("Supplier Screening Report", ss["H1x"]))
    story.append(Paragraph(name or "(name unresolved)", ss["H2x"]))

    if tier == "F":
        # Failure banner — make it unmistakable
        banner = Table([[Paragraph(
            "<b>SCREENING FAILED — JSON PAYLOAD FAILED</b><br/>"
            "No score or tier could be calculated. This is not a judgment about the business. "
            "Re-run screening or review manually.", ss["Bodyx"])]],
            colWidths=[6.6*inch])
        banner.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), HexColor("#FDECEA")),
            ("BOX", (0, 0), (-1, -1), 1, HexColor("#C62828")),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(banner)
        story.append(Spacer(1, 12))
    else:
        score = row.get("total_score")
        story.append(Paragraph(
            f"<b>Tier {tier}</b> &nbsp;|&nbsp; Score {score}/100 &nbsp;|&nbsp; "
            f"Category: {row.get('category') or '—'} &nbsp;|&nbsp; "
            f"Confidence: {round((row.get('overall_confidence') or 0)*100)}%", ss["Metax"]))
        story.append(Spacer(1, 10))

    # Render the markdown report as simple paragraphs
    md = row.get("report_md") or ""
    for line in md.split("\n"):
        line = line.rstrip()
        if not line:
            story.append(Spacer(1, 4)); continue
        if line.startswith("# "):
            continue  # title already shown
        elif line.startswith("### "):
            story.append(Paragraph(line[4:], ss["H2x"]))
        elif line.startswith("## "):
            continue
        elif line.startswith("|"):
            story.append(Paragraph(line.replace("|", " &nbsp; "), ss["Bodyx"]))
        elif line.startswith("```"):
            continue
        elif line.startswith("- "):
            story.append(Paragraph("• " + line[2:].replace("**", ""), ss["Bodyx"]))
        else:
            safe = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            safe = safe.replace("**", "")
            story.append(Paragraph(safe, ss["Bodyx"]))
    doc.build(story)
    return path

if __name__ == "__main__":
    # quick self-test
    p = generate_pdf("test01", "Test Co", {
        "tier": "B", "total_score": 58.8, "category": "services", "overall_confidence": 0.72,
        "report_md": "### Profile\n- Website: test.com\n### Gaps\n- SAM.gov registration"})
    print("wrote", p)