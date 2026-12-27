"""PDF (Türkçe font gömülü), DOCX, Markdown ve güvenli CSV dışa aktarma servisi.

URUN.md kuralları:
- Türkçe font göm (ğüşiöçĞÜŞİÖÇ bozulmadan basılsın), uzun içerikte sayfa başlığı ve satır taşmasını koru.
- Dışa aktarmada kişisel/özel notları KESİNLİKLE çıkar.
- CSV formül enjeksiyonunu önle.
- Taslak öneriler onaylanmış karar gibi görünmesin.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from docx import Document
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.security import safe_csv_cell


_PDF_FONT_REGISTERED: Optional[tuple[str, str]] = None


def _ensure_turkish_pdf_fonts() -> tuple[str, str]:
    """Türkçe karakter destekli TrueType fontları PDF'e gömer."""
    global _PDF_FONT_REGISTERED
    if _PDF_FONT_REGISTERED is not None:
        return _PDF_FONT_REGISTERED

    candidates = [
        # Proje içi yerel fontlar (varsa)
        (
            Path(__file__).resolve().parents[4] / "apps" / "web" / "public" / "fonts" / "Inter-Regular.ttf",
            Path(__file__).resolve().parents[4] / "apps" / "web" / "public" / "fonts" / "Inter-Bold.ttf",
        ),
        # Windows sistem Türkçe destekli fontlar
        (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")),
        (Path("C:/Windows/Fonts/segoeui.ttf"), Path("C:/Windows/Fonts/segoeuib.ttf")),
        (Path("C:/Windows/Fonts/calibri.ttf"), Path("C:/Windows/Fonts/calibrib.ttf")),
        # Linux (Docker / VPS) DejaVu Sans
        (
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ),
        (
            Path("/usr/share/fonts/TTF/DejaVuSans.ttf"),
            Path("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
        ),
    ]

    for reg_path, bold_path in candidates:
        if reg_path.exists():
            pdfmetrics.registerFont(TTFont("MindMeetTR", str(reg_path)))
            if bold_path.exists():
                pdfmetrics.registerFont(TTFont("MindMeetTR-Bold", str(bold_path)))
                _PDF_FONT_REGISTERED = ("MindMeetTR", "MindMeetTR-Bold")
            else:
                _PDF_FONT_REGISTERED = ("MindMeetTR", "MindMeetTR")
            return _PDF_FONT_REGISTERED

    _PDF_FONT_REGISTERED = ("Helvetica", "Helvetica-Bold")
    return _PDF_FONT_REGISTERED


def _xml_escape(s: str) -> str:
    return (
        (s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def render_meeting_markdown(bundle: dict[str, Any]) -> str:
    """Özel notlar HARİÇ toplantı özetini Markdown olarak üretir."""
    m = bundle["meeting"]
    lines = [
        f"# {m['title']}",
        "",
        f"- **Tarih / Saat Dilimi:** {m['local_start']} ({m['timezone']})",
        f"- **Tür:** {m['meeting_type']} · **Durum:** {m['status']}",
        "- **Not:** Kişisel/özel notlar dışa aktarmaya dahil edilmez.",
        "",
        "## Yönetici Özeti",
        bundle.get("executive_summary") or "Henüz yönetici özeti oluşturulmadı.",
        "",
        "## Onaylı Kararlar",
    ]
    decs = bundle.get("decisions", [])
    if decs:
        for d in decs:
            lines.append(f"- **[Onaylı v{d['current_version']}]** {d['title']} *(Kaynak: “{d.get('source_quote') or '-'}”)*")
    else:
        lines.append("- Onaylı karar bulunmuyor.")

    lines.extend(["", "## İnceleme Bekleyen Taslak Öneriler / Teklifler"])
    drafts = [p for p in bundle.get("proposals", []) if p["status"] == "draft"]
    if drafts:
        for p in drafts:
            lines.append(f"- **[TASLAK - {p['kind']}]** {p['text']}")
    else:
        lines.append("- Bekleyen taslak yok.")

    lines.extend(["", "## Görevler"])
    tasks = bundle.get("tasks", [])
    if tasks:
        for t in tasks:
            lines.append(f"- [{t['status']}] {t['title']} (Sorumlu: {t.get('owner_name') or 'Belirsiz'}, Son tarih: {t.get('due_at') or 'Belirtilmedi'})")
    else:
        lines.append("- Görev bulunmuyor.")

    lines.extend(["", "## Açık Sorular"])
    qs = bundle.get("questions", [])
    if qs:
        for q in qs:
            lines.append(f"- [{q['status']}] {q['text']}")
    else:
        lines.append("- Açık soru bulunmuyor.")

    lines.extend(["", "## Riskler"])
    risks = bundle.get("risks", [])
    if risks:
        for r in risks:
            lines.append(f"- [{r['severity']}] {r['title']}")
    else:
        lines.append("- Kayıtlı risk bulunmuyor.")

    lines.extend(["", "## Konuşma Metni (Özel Notlar Hariç)"])
    for s in bundle.get("segments", []):
        mm_ss = f"{s['start_ms'] // 60000:02d}:{(s['start_ms'] // 1000) % 60:02d}"
        lines.append(f"- `{mm_ss}` **{s['speaker_label']}:** {s['text']}")

    return "\n".join(lines) + "\n"


def render_meeting_csv(bundle: dict[str, Any]) -> bytes:
    """Karar, taslak, görev, soru ve riskleri formül-enjeksiyon korumalı CSV olarak üretir."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Tür", "Durum", "Başlık / İçerik", "Sorumlu", "Son Tarih", "Kaynak Alıntı"])

    for d in bundle.get("decisions", []):
        writer.writerow([
            safe_csv_cell("Karar"),
            safe_csv_cell(f"Onaylı v{d['current_version']}"),
            safe_csv_cell(d["title"]),
            safe_csv_cell(d.get("owner_name") or ""),
            safe_csv_cell(d.get("review_date") or ""),
            safe_csv_cell(d.get("source_quote") or ""),
        ])
    for p in bundle.get("proposals", []):
        if p["status"] == "draft":
            writer.writerow([
                safe_csv_cell(f"Taslak ({p['kind']})"),
                safe_csv_cell("Taslak — Onaylanmadı"),
                safe_csv_cell(p["text"]),
                safe_csv_cell(p.get("owner_name_raw") or ""),
                safe_csv_cell(p.get("due_at") or ""),
                safe_csv_cell(p.get("source_quote") or ""),
            ])
    for t in bundle.get("tasks", []):
        writer.writerow([
            safe_csv_cell("Görev"),
            safe_csv_cell(t["status"]),
            safe_csv_cell(t["title"]),
            safe_csv_cell(t.get("owner_name") or ""),
            safe_csv_cell(t.get("due_at") or ""),
            safe_csv_cell(t.get("source_quote") or ""),
        ])
    for q in bundle.get("questions", []):
        writer.writerow([
            safe_csv_cell("Açık Soru"),
            safe_csv_cell(q["status"]),
            safe_csv_cell(q["text"]),
            safe_csv_cell(""),
            safe_csv_cell(""),
            safe_csv_cell(q.get("source_quote") or ""),
        ])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def render_meeting_docx(bundle: dict[str, Any]) -> bytes:
    """Özel notlar HARİÇ toplantı tutanağını DOCX olarak üretir."""
    doc = Document()
    m = bundle["meeting"]
    doc.add_heading(f"MindMeet AI — {m['title']}", level=0)
    doc.add_paragraph(f"Tarih: {m['local_start']} ({m['timezone']}) | Tür: {m['meeting_type']}")
    doc.add_paragraph("Güvenlik notu: Kişisel/özel notlar dışa aktarmadan çıkarılmıştır.")

    doc.add_heading("Yönetici Özeti", level=1)
    doc.add_paragraph(bundle.get("executive_summary") or "Özet henüz oluşturulmadı.")

    doc.add_heading("Onaylı Kararlar", level=1)
    for d in bundle.get("decisions", []):
        doc.add_paragraph(f"[Onaylı v{d['current_version']}] {d['title']}", style="List Bullet")

    doc.add_heading("Taslak Öneriler (Henüz Onaylanmadı)", level=1)
    for p in bundle.get("proposals", []):
        if p["status"] == "draft":
            doc.add_paragraph(f"[TASLAK - {p['kind']}] {p['text']}", style="List Bullet")

    doc.add_heading("Görevler", level=1)
    for t in bundle.get("tasks", []):
        doc.add_paragraph(
            f"[{t['status']}] {t['title']} — Sorumlu: {t.get('owner_name') or 'Belirsiz'} | Son tarih: {t.get('due_at') or 'Belirtilmedi'}",
            style="List Bullet",
        )

    doc.add_heading("Açık Sorular", level=1)
    for q in bundle.get("questions", []):
        doc.add_paragraph(f"[{q['status']}] {q['text']}", style="List Bullet")

    doc.add_heading("Konuşma Metni", level=1)
    for s in bundle.get("segments", []):
        mm_ss = f"{s['start_ms'] // 60000:02d}:{(s['start_ms'] // 1000) % 60:02d}"
        doc.add_paragraph(f"[{mm_ss}] {s['speaker_label']}: {s['text']}")

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def render_meeting_pdf(bundle: dict[str, Any]) -> bytes:
    """Türkçe font gömülü, uzun metinde sayfa başlığı ve satır taşması kontrollü PDF üretir."""
    reg_font, bold_font = _ensure_turkish_pdf_fonts()
    buf = io.BytesIO()
    m = bundle["meeting"]
    title_str = m["title"]
    gen_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def on_page(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont(bold_font, 9)
        canvas.setFillColor(colors.HexColor("#234FD5"))
        canvas.drawString(18 * mm, A4[1] - 12 * mm, "MindMeet AI • Sınır Tanımazlar")
        canvas.setFont(reg_font, 8.5)
        canvas.setFillColor(colors.HexColor("#52627B"))
        canvas.drawRightString(A4[0] - 18 * mm, A4[1] - 12 * mm, title_str[:55])
        canvas.setStrokeColor(colors.HexColor("#DDE4EF"))
        canvas.line(18 * mm, A4[1] - 15 * mm, A4[0] - 18 * mm, A4[1] - 15 * mm)
        canvas.drawString(18 * mm, 12 * mm, f"Üretildi: {gen_str} · Özel notlar hariçtir")
        canvas.drawRightString(A4[0] - 18 * mm, 12 * mm, f"Sayfa {doc_obj.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=22 * mm,
        bottomMargin=20 * mm,
        title=f"MindMeet AI — {title_str}",
    )

    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("MMH1", parent=styles["Heading1"], fontName=bold_font, fontSize=18, leading=24, textColor=colors.HexColor("#121D34"), spaceAfter=6)
    h2 = ParagraphStyle("MMH2", parent=styles["Heading2"], fontName=bold_font, fontSize=13, leading=18, textColor=colors.HexColor("#234FD5"), spaceBefore=12, spaceAfter=5)
    body = ParagraphStyle("MMBody", parent=styles["BodyText"], fontName=reg_font, fontSize=10, leading=15, textColor=colors.HexColor("#121D34"), wordWrap="CJK")
    muted = ParagraphStyle("MMMuted", parent=body, fontSize=9, leading=13, textColor=colors.HexColor("#52627B"))

    story: list[Any] = [
        Paragraph(_xml_escape(title_str), h1),
        Paragraph(_xml_escape(f"Tarih: {m['local_start']} ({m['timezone']}) · Tür: {m['meeting_type']} · Durum: {m['status']}"), muted),
        Spacer(1, 6),
        Paragraph("Yönetici Özeti", h2),
        Paragraph(_xml_escape(bundle.get("executive_summary") or "Özet henüz oluşturulmadı."), body),
    ]

    story.append(Paragraph("Onaylı Kararlar", h2))
    decs = bundle.get("decisions", [])
    if decs:
        rows = [[Paragraph("<b>Sürüm</b>", body), Paragraph("<b>Karar</b>", body), Paragraph("<b>Kaynak Alıntı</b>", body)]]
        for d in decs:
            rows.append([
                Paragraph(f"v{d['current_version']}", body),
                Paragraph(_xml_escape(d["title"]), body),
                Paragraph(_xml_escape(d.get("source_quote") or "-"), muted),
            ])
        tbl = Table(rows, colWidths=[18 * mm, 88 * mm, 68 * mm], repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF0FF")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#DDE4EF")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(tbl)
    else:
        story.append(Paragraph("Onaylı karar bulunmuyor.", muted))

    drafts = [p for p in bundle.get("proposals", []) if p["status"] == "draft"]
    if drafts:
        story.append(Paragraph("İnceleme Bekleyen Taslak Öneriler (Onaylanmadı)", h2))
        for p in drafts:
            story.append(Paragraph(_xml_escape(f"• [TASLAK / {p['kind']}] {p['text']}"), body))

    story.append(Paragraph("Görevler", h2))
    tasks = bundle.get("tasks", [])
    if tasks:
        rows = [[Paragraph("<b>Görev</b>", body), Paragraph("<b>Sorumlu</b>", body), Paragraph("<b>Son Tarih</b>", body), Paragraph("<b>Durum</b>", body)]]
        for t in tasks:
            rows.append([
                Paragraph(_xml_escape(t["title"]), body),
                Paragraph(_xml_escape(t.get("owner_name") or "Belirsiz"), body),
                Paragraph(_xml_escape(t.get("due_at") or "—"), body),
                Paragraph(_xml_escape(t["status"]), muted),
            ])
        tbl = Table(rows, colWidths=[78 * mm, 36 * mm, 32 * mm, 28 * mm], repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F7FB")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#DDE4EF")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(tbl)
    else:
        story.append(Paragraph("Görev bulunmuyor.", muted))

    story.append(Paragraph("Açık Sorular", h2))
    qs = bundle.get("questions", [])
    if qs:
        for q in qs:
            story.append(Paragraph(_xml_escape(f"• [{q['status']}] {q['text']}"), body))
    else:
        story.append(Paragraph("Açık soru bulunmuyor.", muted))

    story.append(Paragraph("Konuşma Metni (Özel Notlar Hariç)", h2))
    for s in bundle.get("segments", []):
        mm_ss = f"{s['start_ms'] // 60000:02d}:{(s['start_ms'] // 1000) % 60:02d}"
        story.append(Paragraph(_xml_escape(f"[{mm_ss}] {s['speaker_label']}: {s['text']}"), body))

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
