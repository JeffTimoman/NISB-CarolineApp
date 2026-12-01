"""Generate official BCA SPK documents in both Word (.docx) and PDF (.pdf) formats."""
from __future__ import annotations

import html
import io
import os
import re
from pathlib import Path
from typing import Any

import fitz
from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

BCA_LOGO_PATH = Path(__file__).resolve().parents[1] / "static" / "img" / "bca.png"
FOOTER_TITLE = "PT BANK CENTRAL ASIA TBK"
FOOTER_ADDRESS = (
    "Head Office: Menara BCA Grand Indonesia, Jl. M. H. Thamrin No. 1 Jakarta 10310 "
    "Tel. (021) 2358-8000 Fax. (021) 2358-8300"
)


def _vendor_recipient(vendor: str, settings: dict[str, str]) -> tuple[str, str]:
    vl = (vendor or "").strip().lower()
    if "telkom" in vl:
        return (
            settings.get("spk_telkomsel_company", "PT Telekomunikasi Selular"),
            settings.get("spk_telkomsel_up", "UP. Pak Satya"),
        )
    if "indosat" in vl or vl == "ioh":
        return (
            settings.get("spk_indosat_company", "PT Indosat"),
            settings.get("spk_indosat_up", "UP. Ibu Isabella"),
        )
    return (f"PT {vendor}", "UP. -")


def build_spk_filename(category: str, vendor: str, items: list[dict[str, Any]], report_period: str, ext: str) -> str:
    """Build clean filename matching official naming convention."""
    if len(items) == 1:
        loc = items[0].get("lokasi", "").strip()
        if category == "Dismantle":
            base = f"SPK Dismantle Layanan GBR {vendor} untuk {loc}"
        elif category == "Relokasi":
            base = f"SPK Relokasi Layanan GBR {vendor} {loc}"
        else:
            base = f"SPK Instalasi Layanan GBR {vendor} untuk {loc}"
    else:
        base = f"SPK {category} Layanan GBR {vendor} untuk ATM {report_period}"
    # Sanitize filesystem-unsafe characters
    safe = re.sub(r'[\\/:*?"<>|]+', " ", base)
    safe = re.sub(r"\s+", " ", safe).strip()
    return f"{safe}.{ext.lstrip('.')}"


def _build_spk_content(
    category: str,
    vendor: str,
    items: list[dict[str, Any]],
    report_period: str,
    letter_month: str,
    letter_year: int | str,
    settings: dict[str, str],
) -> dict[str, Any]:
    """Build normalized structured content shared by both DOCX and PDF generators."""
    is_single = len(items) == 1
    first = items[0] if items else {}
    company, up_line = _vendor_recipient(vendor, settings)

    city = (settings.get("spk_city") or "Jakarta").strip()
    letter_prefix = (settings.get("spk_letter_prefix") or "/IIO/").strip()
    if not letter_prefix.startswith("/"):
        letter_prefix = "/" + letter_prefix
    if not letter_prefix.endswith("/"):
        letter_prefix = letter_prefix + "/"

    signer_name = (settings.get("spk_signer_name") or "ALEXANDER ARYO NUGROHO").strip()
    signer_title = (settings.get("spk_signer_title") or "PJS Kabiro NIS B").strip()
    created_by = (settings.get("spk_created_by") or "By : OLN").strip()
    pic_raw = settings.get("spk_pic_lokasi") or "Ibu Rara (0857-7536-9737)\nIbu Anggi (0813-7740-6627)"
    pic_lines = [line.strip() for line in pic_raw.splitlines() if line.strip()]
    bandwidth = (settings.get("spk_bandwidth") or "64 Kbps").strip()
    kuota = (settings.get("spk_kuota") or "1 Gb").strip()
    jenis_relokasi = (settings.get("spk_jenis_relokasi") or "Outdoor").strip()

    if is_single:
        loc = first.get("lokasi", "").strip()
        if category == "Dismantle":
            perihal = f"Perihal: SPK Dismantle Layanan GBR {vendor} {loc}"
        elif category == "Relokasi":
            perihal = f"Perihal: SPK Relokasi Layanan GBR {vendor} untuk ATM {loc}"
        else:
            perihal = f"Perihal: SPK Instalasi Layanan GBR {vendor} untuk ATM {loc}"
    else:
        perihal = f"Perihal: SPK {category} Layanan GBR {vendor} untuk ATM {report_period}"

    if category == "Instalasi":
        intro_prefix = "Sehubungan dengan kebutuhan link komunikasi cabang PT. Bank Central Asia Tbk. (BCA), kami mohon untuk dilakukan "
        intro_bold = "Instalasi Jaringan Komunikasi"
        summary_rows = [
            ("Nama Cabang", first.get("lokasi", "") if is_single else "Terlampir", True),
            ("Alamat", first.get("alamat", "") if is_single else "Terlampir", not is_single),
            ("Tanggal Memo", first.get("tanggal_memo", "") if is_single else "Terlampir", not is_single),
            ("Layanan", f"GBR {vendor}", False),
            ("Bandwidth", bandwidth, False),
            ("Kuota", kuota, False),
            ("PIC Lokasi", "\n\n".join(pic_lines), False),
        ]
    elif category == "Relokasi":
        intro_prefix = "Sehubungan dengan kebutuhan komunikasi cabang PT. Bank Central Asia Tbk. (BCA), kami mohon untuk dilakukan "
        intro_bold = "Relokasi Jaringan Komunikasi"
        alamat_lama_val = (
            f"{first.get('lokasi', '')}\n{first.get('alamat_lama', first.get('alamat', ''))}".strip()
            if is_single
            else "Terlampir"
        )
        alamat_baru_val = (
            f"{first.get('lokasi_baru', '')}\n{first.get('alamat_baru', '')}".strip()
            if is_single
            else "Terlampir"
        )
        summary_rows = [
            ("Lokasi", first.get("lokasi", "") if is_single else "Terlampir", not is_single),
            ("Jenis Relokasi", jenis_relokasi, False),
            ("Alamat Lama", alamat_lama_val, not is_single),
            ("Alamat Baru", alamat_baru_val, not is_single),
            ("Tanggal Memo", first.get("tanggal_memo", "") if is_single else "Terlampir", not is_single),
            ("PIC Lokasi", "\n\n".join(pic_lines), False),
        ]
    else:  # Dismantle
        intro_prefix = "Sehubungan dengan perubahan link komunikasi cabang PT. Bank Central Asia Tbk. (BCA), kami mohon untuk dilakukan "
        intro_bold = "Dismantle Jaringan Komunikasi"
        summary_rows = [
            ("Lokasi", first.get("lokasi", "") if is_single else "Terlampir", True),
            ("Alamat", first.get("alamat", "") if is_single else "Terlampir", not is_single),
            ("Tanggal Memo", first.get("tanggal_memo", "") if is_single else "Terlampir", not is_single),
            ("Layanan", f"GBR {vendor}", is_single),
            ("PIC Lokasi", "\n\n".join(pic_lines), False),
        ]

    return {
        "category": category,
        "vendor": vendor,
        "is_single": is_single,
        "items": items,
        "no_text": f"No:     {letter_prefix}{letter_year}",
        "date_text": f"{city},     {letter_month} {letter_year}",
        "company": company,
        "up_line": up_line,
        "perihal": perihal,
        "intro_prefix": intro_prefix,
        "intro_bold": intro_bold,
        "summary_rows": summary_rows,
        "signer_name": signer_name,
        "signer_title": signer_title,
        "created_by": created_by,
    }


# ---------------------------------------------------------------------------
# WORD (.docx) GENERATOR
# ---------------------------------------------------------------------------

def _set_cell_margins(cell, top=80, bottom=80, left=120, right=120):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def _set_table_borders(table, color="555555", sz="4"):
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'  <w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'  <w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'  <w:insideH w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'  <w:insideV w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f"</w:tblBorders>"
    )
    tblPr.append(borders)


def _set_table_no_borders(table):
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '  <w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        "</w:tblBorders>"
    )
    tblPr.append(borders)


def _set_paragraph_bottom_border(paragraph, color="000000", sz="12"):
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="2" w:color="{color}"/>'
        f"</w:pBdr>"
    )
    pPr.append(pBdr)


def _prevent_row_split(row):
    trPr = row._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:cantSplit"))


def _keep_table_together(table):
    for r_idx, row in enumerate(table.rows):
        _prevent_row_split(row)
        if r_idx < len(table.rows) - 1:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.paragraph_format.keep_with_next = True


def _set_col_widths(table, widths_cm: tuple[float, float]):
    table.autofit = False
    for row in table.rows:
        for i, w in enumerate(widths_cm):
            row.cells[i].width = Cm(w)


def generate_spk_docx_bytes(
    category: str,
    vendor: str,
    items: list[dict[str, Any]],
    report_period: str,
    letter_month: str,
    letter_year: int | str,
    settings: dict[str, str],
) -> bytes:
    """Generate a single SPK Word (.docx) document and return its bytes."""
    data = _build_spk_content(category, vendor, items, report_period, letter_month, letter_year, settings)
    doc = Document()

    # Page setup (A4)
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.4)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.8)
    section.header_distance = Cm(0.8)
    section.footer_distance = Cm(1.0)

    # Base Normal style
    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(0x00, 0x00, 0x00)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(4)

    # Header with BCA logo
    header = section.header
    hp = header.paragraphs[0]
    hp.paragraph_format.space_before = Pt(0)
    hp.paragraph_format.space_after = Pt(6)
    if BCA_LOGO_PATH.is_file():
        hp.add_run().add_picture(str(BCA_LOGO_PATH), width=Cm(3.8))

    # Footer with BCA legal line
    footer = section.footer
    fp1 = footer.paragraphs[0]
    fp1.paragraph_format.space_before = Pt(0)
    fp1.paragraph_format.space_after = Pt(2)
    r_ft = fp1.add_run(FOOTER_TITLE)
    r_ft.bold = True
    r_ft.font.name = "Times New Roman"
    r_ft.font.size = Pt(10.5)
    _set_paragraph_bottom_border(fp1, color="000000", sz="10")

    fp2 = footer.add_paragraph()
    fp2.paragraph_format.space_before = Pt(2)
    fp2.paragraph_format.space_after = Pt(0)
    r_fa = fp2.add_run(FOOTER_ADDRESS)
    r_fa.font.name = "Times New Roman"
    r_fa.font.size = Pt(8)

    # Top No & Date row (2-column borderless table)
    top_tbl = doc.add_table(rows=1, cols=2)
    top_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_no_borders(top_tbl)
    _set_col_widths(top_tbl, (8.7, 8.7))

    c_left = top_tbl.cell(0, 0)
    p_no = c_left.paragraphs[0]
    p_no.paragraph_format.space_after = Pt(0)
    r_no = p_no.add_run(data["no_text"])
    r_no.font.size = Pt(11)

    c_right = top_tbl.cell(0, 1)
    p_dt = c_right.paragraphs[0]
    p_dt.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_dt.paragraph_format.space_after = Pt(0)
    r_dt = p_dt.add_run(data["date_text"])
    r_dt.font.size = Pt(11)

    # Blank line
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_after = Pt(6)

    # Recipient block
    for line in ("Kepada Yth,", data["company"], data["up_line"], "Di Tempat"):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(1)
        r = p.add_run(line)
        r.font.size = Pt(10.5)

    p_sp2 = doc.add_paragraph()
    p_sp2.paragraph_format.space_after = Pt(6)

    # Perihal
    p_perihal = doc.add_paragraph()
    p_perihal.paragraph_format.space_after = Pt(10)
    r_perihal = p_perihal.add_run(data["perihal"])
    r_perihal.bold = True
    r_perihal.underline = True
    r_perihal.font.size = Pt(11)

    # Opening paragraph
    p_intro = doc.add_paragraph()
    p_intro.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_intro.paragraph_format.space_after = Pt(10)
    p_intro.add_run(data["intro_prefix"]).font.size = Pt(10)
    r_ib = p_intro.add_run(data["intro_bold"])
    r_ib.bold = True
    r_ib.font.size = Pt(10)
    p_intro.add_run(" dengan rincian sebagai berikut :").font.size = Pt(10)

    # Summary detail table
    summary_tbl = doc.add_table(rows=len(data["summary_rows"]), cols=2)
    summary_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(summary_tbl, color="444444", sz="4")
    for idx, (label, value, is_bold) in enumerate(data["summary_rows"]):
        row = summary_tbl.rows[idx]
        _prevent_row_split(row)
        c0, c1 = row.cells[0], row.cells[1]
        c0.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        c1.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _set_cell_margins(c0, top=90, bottom=90, left=120, right=120)
        _set_cell_margins(c1, top=90, bottom=90, left=120, right=120)

        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_after = Pt(0)
        r0 = p0.add_run(label)
        r0.font.size = Pt(10)

        p1 = c1.paragraphs[0]
        p1.paragraph_format.space_after = Pt(0)
        r1 = p1.add_run(value)
        r1.bold = bool(is_bold)
        r1.font.size = Pt(10)
    _set_col_widths(summary_tbl, (3.6, 13.8))

    # Closing paragraphs
    p_pks = doc.add_paragraph()
    p_pks.paragraph_format.space_before = Pt(12)
    p_pks.paragraph_format.space_after = Pt(6)
    p_pks.add_run(f"Pengerjaan {category} Layanan Link ").font.size = Pt(10)
    r_gbr = p_pks.add_run("GBR")
    r_gbr.bold = True
    r_gbr.font.size = Pt(10)
    p_pks.add_run(" di lokasi terlampir hendaknya mengacu pada ").font.size = Pt(10)
    r_pks = p_pks.add_run("Perjanjian Kerja Sama (PKS)")
    r_pks.bold = True
    r_pks.font.size = Pt(10)
    p_pks.add_run(" antara ").font.size = Pt(10)
    r_v = p_pks.add_run(vendor)
    r_v.bold = bool(data["is_single"])
    r_v.font.size = Pt(10)
    p_pks.add_run(" dan BCA").font.size = Pt(10)

    p_closing = doc.add_paragraph()
    p_closing.paragraph_format.space_after = Pt(14)
    p_closing.add_run("Demikian kami sampaikan dan terima kasih atas kerja sama yang baik.").font.size = Pt(10)

    # Signature block
    p_hormat = doc.add_paragraph()
    p_hormat.paragraph_format.space_after = Pt(48)
    p_hormat.add_run("Hormat Kami,").font.size = Pt(10)

    p_sig_name = doc.add_paragraph()
    p_sig_name.paragraph_format.space_after = Pt(1)
    r_sn = p_sig_name.add_run(data["signer_name"])
    r_sn.bold = True
    r_sn.underline = True
    r_sn.font.size = Pt(10.5)

    p_sig_title = doc.add_paragraph()
    p_sig_title.paragraph_format.space_after = Pt(14)
    r_st = p_sig_title.add_run(data["signer_title"])
    r_st.bold = True
    r_st.font.size = Pt(10.5)

    p_by = doc.add_paragraph()
    p_by.paragraph_format.space_after = Pt(0)
    r_by = p_by.add_run(data["created_by"])
    r_by.bold = True
    r_by.font.size = Pt(8.5)

    # LAMPIRAN section (when multiple items)
    if not data["is_single"] and data["items"]:
        doc.add_page_break()
        p_lamp = doc.add_paragraph()
        p_lamp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_lamp.paragraph_format.space_after = Pt(10)
        r_lamp = p_lamp.add_run("LAMPIRAN")
        r_lamp.bold = True
        r_lamp.font.size = Pt(11.5)

        for item in data["items"]:
            if category == "Relokasi":
                card_rows = [
                    ("Lokasi", item.get("lokasi", "")),
                    ("Alamat Lama", f"{item.get('lokasi', '')}\n{item.get('alamat_lama', item.get('alamat', ''))}".strip()),
                    ("Alamat Baru", f"{item.get('lokasi_baru', '')}\n{item.get('alamat_baru', '')}".strip()),
                    ("Tanggal Memo", item.get("tanggal_memo", "")),
                ]
            else:
                card_rows = [
                    ("Lokasi", item.get("lokasi", "")),
                    ("Alamat", item.get("alamat", "")),
                    ("Tanggal Memo", item.get("tanggal_memo", "")),
                ]
            card_tbl = doc.add_table(rows=len(card_rows), cols=2)
            card_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            _set_table_borders(card_tbl, color="444444", sz="4")
            for idx, (lbl, val) in enumerate(card_rows):
                row = card_tbl.rows[idx]
                c0, c1 = row.cells[0], row.cells[1]
                _set_cell_margins(c0, top=60, bottom=60, left=100, right=100)
                _set_cell_margins(c1, top=60, bottom=60, left=100, right=100)
                p0 = c0.paragraphs[0]
                p0.paragraph_format.space_after = Pt(0)
                p0.add_run(lbl).font.size = Pt(9.5)
                p1 = c1.paragraphs[0]
                p1.paragraph_format.space_after = Pt(0)
                p1.add_run(val).font.size = Pt(9.5)
            _set_col_widths(card_tbl, (3.2, 14.2))
            _keep_table_together(card_tbl)

            spacer = doc.add_paragraph()
            spacer.paragraph_format.space_before = Pt(0)
            spacer.paragraph_format.space_after = Pt(8)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# PDF GENERATOR (direct PyMuPDF layout — exact full-width tables & zero splits)
# ---------------------------------------------------------------------------

def _esc(text: str) -> str:
    return html.escape(text or "").replace("\n", "<br/>")


def _wrap_lines(text: str, fontname: str, fontsize: float, max_width: float) -> list[str]:
    """Word-wrap text into lines that fit within max_width using exact PDF font metrics."""
    lines: list[str] = []
    for para in (text or "").split("\n"):
        if not para.strip():
            lines.append("")
            continue
        words = para.split(" ")
        cur = ""
        for w in words:
            candidate = f"{cur} {w}".strip() if cur else w
            if fitz.get_text_length(candidate, fontname=fontname, fontsize=fontsize) <= max_width:
                cur = candidate
            else:
                if cur:
                    lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
    return lines or [""]


def _draw_header_footer(page: fitz.Page, logo_bytes: bytes | None) -> None:
    rect = page.rect
    margin_x = 50.0
    if logo_bytes:
        page.insert_image(fitz.Rect(margin_x, 24, margin_x + 110, 58), stream=logo_bytes, keep_proportion=True)

    y_title = rect.height - 54
    y_line = rect.height - 49
    y_addr = rect.height - 37
    page.insert_text(fitz.Point(margin_x, y_title), FOOTER_TITLE, fontname="tibo", fontsize=10.5, color=(0, 0, 0))
    page.draw_line(fitz.Point(margin_x, y_line), fitz.Point(rect.width - margin_x, y_line), color=(0, 0, 0), width=1.2)
    page.insert_text(fitz.Point(margin_x, y_addr), FOOTER_ADDRESS, fontname="tiro", fontsize=7.8, color=(0, 0, 0))


def _measure_two_col_table(
    rows: list[tuple[str, str, bool]],
    col1_w: float,
    col2_w: float,
    fontsize: float,
    pad_x: float,
    pad_y: float,
    line_h: float,
) -> tuple[float, list[tuple[float, list[str], list[str], bool]]]:
    measured = []
    total_h = 0.0
    for label, value, is_bold in rows:
        f_val = "hebo" if is_bold else "helv"
        l_lines = _wrap_lines(label, "helv", fontsize, col1_w - 2 * pad_x)
        v_lines = _wrap_lines(value, f_val, fontsize, col2_w - 2 * pad_x)
        n_lines = max(len(l_lines), len(v_lines), 1)
        row_h = n_lines * line_h + 2 * pad_y
        measured.append((row_h, l_lines, v_lines, is_bold))
        total_h += row_h
    return total_h, measured


def _draw_two_col_table(
    page: fitz.Page,
    x: float,
    y: float,
    col1_w: float,
    col2_w: float,
    measured: list[tuple[float, list[str], list[str], bool]],
    fontsize: float,
    pad_x: float,
    pad_y: float,
    line_h: float,
    vcenter: bool = False,
) -> float:
    border_color = (0.27, 0.27, 0.27)
    cur_y = y
    for row_h, l_lines, v_lines, is_bold in measured:
        r1 = fitz.Rect(x, cur_y, x + col1_w, cur_y + row_h)
        r2 = fitz.Rect(x + col1_w, cur_y, x + col1_w + col2_w, cur_y + row_h)
        page.draw_rect(r1, color=border_color, width=0.6)
        page.draw_rect(r2, color=border_color, width=0.6)

        # Draw left cell lines
        if vcenter:
            l_start = cur_y + (row_h - len(l_lines) * line_h) / 2 + fontsize * 0.85
        else:
            l_start = cur_y + pad_y + fontsize * 0.85
        for i, ln in enumerate(l_lines):
            if ln:
                page.insert_text(fitz.Point(x + pad_x, l_start + i * line_h), ln, fontname="helv", fontsize=fontsize)

        # Draw right cell lines
        f_val = "hebo" if is_bold else "helv"
        if vcenter:
            v_start = cur_y + (row_h - len(v_lines) * line_h) / 2 + fontsize * 0.85
        else:
            v_start = cur_y + pad_y + fontsize * 0.85
        for i, ln in enumerate(v_lines):
            if ln:
                page.insert_text(
                    fitz.Point(x + col1_w + pad_x, v_start + i * line_h),
                    ln,
                    fontname=f_val,
                    fontsize=fontsize,
                )
        cur_y += row_h
    return cur_y


def _insert_rich_block(page: fitz.Page, x: float, y: float, width: float, html_body: str, max_h: float = 120.0) -> float:
    """Insert an HTML snippet with PyMuPDF Story and return the bottom Y coordinate."""
    story = fitz.Story(
        html=f"<html><body style='font-family:sans-serif;font-size:10pt;line-height:1.38;margin:0;padding:0;color:#000;'>{html_body}</body></html>"
    )
    rect = fitz.Rect(x, y, x + width, y + max_h)
    _, filled = story.place(rect)
    # Render using insert_htmlbox on exact rect
    page.insert_htmlbox(
        fitz.Rect(x, y, x + width, y + max_h),
        f"<div style='font-family:sans-serif;font-size:10pt;line-height:1.38;color:#000;'>{html_body}</div>",
    )
    return filled[3]


def generate_spk_pdf_bytes(
    category: str,
    vendor: str,
    items: list[dict[str, Any]],
    report_period: str,
    letter_month: str,
    letter_year: int | str,
    settings: dict[str, str],
) -> bytes:
    """Generate a single SPK PDF document matching official BCA layout and return its bytes."""
    data = _build_spk_content(category, vendor, items, report_period, letter_month, letter_year, settings)
    logo_bytes = BCA_LOGO_PATH.read_bytes() if BCA_LOGO_PATH.is_file() else None

    doc = fitz.open()
    page_w, page_h = fitz.paper_size("a4")  # 595 x 842
    margin_x = 50.0
    content_w = page_w - 2 * margin_x  # 495.0
    content_top = 82.0
    content_bottom = page_h - 72.0

    # --- PAGE 1 ---
    page = doc.new_page(width=page_w, height=page_h)
    _draw_header_footer(page, logo_bytes)
    y = content_top

    # Top row: No (left) and City, Month Year (right)
    page.insert_text(fitz.Point(margin_x, y), data["no_text"], fontname="helv", fontsize=10.5)
    dt_w = fitz.get_text_length(data["date_text"], fontname="helv", fontsize=10.5)
    page.insert_text(fitz.Point(margin_x + content_w - dt_w, y), data["date_text"], fontname="helv", fontsize=10.5)
    y += 28.0

    # Recipient block
    for line in ("Kepada Yth,", data["company"], data["up_line"], "Di Tempat"):
        page.insert_text(fitz.Point(margin_x, y), line, fontname="helv", fontsize=10.0)
        y += 14.0
    y += 14.0

    # Perihal (bold + underlined, wrapped if long)
    perihal_lines = _wrap_lines(data["perihal"], "hebo", 10.5, content_w)
    for ln in perihal_lines:
        page.insert_text(fitz.Point(margin_x, y), ln, fontname="hebo", fontsize=10.5)
        ln_w = fitz.get_text_length(ln, fontname="hebo", fontsize=10.5)
        page.draw_line(fitz.Point(margin_x, y + 2), fitz.Point(margin_x + ln_w, y + 2), color=(0, 0, 0), width=0.9)
        y += 15.0
    y += 8.0

    # Intro paragraph
    intro_html = (
        f"<div style='text-align:justify;'>{_esc(data['intro_prefix'])}"
        f"<b>{_esc(data['intro_bold'])}</b> dengan rincian sebagai berikut :</div>"
    )
    y = _insert_rich_block(page, margin_x, y, content_w, intro_html, max_h=60.0) + 12.0

    # Summary detail table (full width 495pt)
    col1_w = 108.0
    col2_w = content_w - col1_w
    _, measured = _measure_two_col_table(data["summary_rows"], col1_w, col2_w, 9.8, pad_x=8.0, pad_y=7.5, line_h=13.5)
    y = _draw_two_col_table(page, margin_x, y, col1_w, col2_w, measured, 9.8, pad_x=8.0, pad_y=7.5, line_h=13.5, vcenter=True)
    y += 14.0

    # Closing paragraphs
    vendor_html = f"<b>{_esc(vendor)}</b>" if data["is_single"] else _esc(vendor)
    pks_html = (
        f"<div style='text-align:justify;'>Pengerjaan {_esc(category)} Layanan Link <b>GBR</b> "
        f"di lokasi terlampir hendaknya mengacu pada <b>Perjanjian Kerja Sama (PKS)</b> "
        f"antara {vendor_html} dan BCA</div>"
    )
    y = _insert_rich_block(page, margin_x, y, content_w, pks_html, max_h=60.0) + 6.0

    closing_text = "Demikian kami sampaikan dan terima kasih atas kerja sama yang baik."
    page.insert_text(fitz.Point(margin_x, y + 10), closing_text, fontname="helv", fontsize=10.0)
    y += 30.0

    # Signature block
    page.insert_text(fitz.Point(margin_x, y), "Hormat Kami,", fontname="helv", fontsize=10.0)
    y += 66.0

    sig_name = data["signer_name"]
    page.insert_text(fitz.Point(margin_x, y), sig_name, fontname="hebo", fontsize=10.5)
    sn_w = fitz.get_text_length(sig_name, fontname="hebo", fontsize=10.5)
    page.draw_line(fitz.Point(margin_x, y + 2), fitz.Point(margin_x + sn_w, y + 2), color=(0, 0, 0), width=0.9)
    y += 14.0

    page.insert_text(fitz.Point(margin_x, y), data["signer_title"], fontname="hebo", fontsize=10.5)
    y += 26.0

    page.insert_text(fitz.Point(margin_x, y), data["created_by"], fontname="hebo", fontsize=8.5)

    # --- LAMPIRAN PAGES (only when multiple items) ---
    if not data["is_single"] and data["items"]:
        page = doc.new_page(width=page_w, height=page_h)
        _draw_header_footer(page, logo_bytes)
        y = content_top

        lamp_title = "LAMPIRAN"
        lt_w = fitz.get_text_length(lamp_title, fontname="hebo", fontsize=11.0)
        page.insert_text(fitz.Point((page_w - lt_w) / 2, y), lamp_title, fontname="hebo", fontsize=11.0)
        y += 14.0

        l_col1_w = 96.0
        l_col2_w = content_w - l_col1_w

        for item in data["items"]:
            if category == "Relokasi":
                card_rows = [
                    ("Lokasi", item.get("lokasi", ""), False),
                    ("Alamat Lama", f"{item.get('lokasi', '')}\n{item.get('alamat_lama', item.get('alamat', ''))}".strip(), False),
                    ("Alamat Baru", f"{item.get('lokasi_baru', '')}\n{item.get('alamat_baru', '')}".strip(), False),
                    ("Tanggal Memo", item.get("tanggal_memo", ""), False),
                ]
            else:
                card_rows = [
                    ("Lokasi", item.get("lokasi", ""), False),
                    ("Alamat", item.get("alamat", ""), False),
                    ("Tanggal Memo", item.get("tanggal_memo", ""), False),
                ]
            card_h, card_measured = _measure_two_col_table(
                card_rows, l_col1_w, l_col2_w, fontsize=9.3, pad_x=7.0, pad_y=4.8, line_h=12.6
            )
            # Never split a Lampiran card across pages!
            if y + card_h > content_bottom:
                page = doc.new_page(width=page_w, height=page_h)
                _draw_header_footer(page, logo_bytes)
                y = content_top - 4.0

            y = _draw_two_col_table(
                page, margin_x, y, l_col1_w, l_col2_w, card_measured,
                fontsize=9.3, pad_x=7.0, pad_y=4.8, line_h=12.6, vcenter=False,
            )
            y += 11.0

    out = doc.tobytes(deflate=True)
    doc.close()
    return out
