"""Parser for monthly Memo VSAT / Jarkom Excel files to extract GBR SPK items."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, BinaryIO

import openpyxl

INDONESIAN_MONTHS = [
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
]

MONTH_NAME_TO_NUM = {
    "januari": 1, "jan": 1, "january": 1,
    "februari": 2, "feb": 2, "february": 2,
    "maret": 3, "mar": 3, "march": 3,
    "april": 4, "apr": 4,
    "mei": 5, "may": 5,
    "juni": 6, "jun": 6, "june": 6,
    "juli": 7, "jul": 7, "july": 7,
    "agustus": 8, "agu": 8, "agt": 8, "aug": 8, "august": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "oct": 10, "october": 10,
    "november": 11, "nov": 11,
    "desember": 12, "des": 12, "dec": 12, "december": 12,
}

CATEGORY_ORDER = ["Instalasi", "Relokasi", "Dismantle"]


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    # Collapse spaces on each line while preserving intentional newlines
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def normalize_memo_date(raw: str) -> tuple[str, tuple[int, int, int]]:
    """Return (display_date, (year, month, day)) for Indonesian memo date strings."""
    text = clean_text(raw)
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", text)
    if m:
        day = int(m.group(1))
        month_raw = m.group(2).lower()
        year = int(m.group(3))
        month_num = MONTH_NAME_TO_NUM.get(month_raw, 0)
        if month_num:
            month_name = INDONESIAN_MONTHS[month_num - 1]
            return f"{day} {month_name} {year}", (year, month_num, day)
        return f"{day} {m.group(2)} {year}", (year, 0, day)
    return text, (9999, 99, 99)


def normalize_vendor(raw: Any) -> str | None:
    text = clean_text(raw)
    if not text:
        return None
    lower = text.lower()
    if "telkom" in lower:
        # In GBR rows, both "Telkomsel" and "Telkom" refer to Telkomsel
        return "Telkomsel"
    if "indosat" in lower or lower == "ioh":
        return "Indosat"
    if "xl" in lower:
        return "XL"
    if "smartfren" in lower:
        return "Smartfren"
    return text


def detect_vendor_in_row(vals: list[Any], start_col_idx: int = 8) -> str | None:
    """Scan row cells from Komunikasi/Vendor columns onward to handle shifted columns."""
    candidates = vals[start_col_idx:]
    for v in candidates:
        text = clean_text(v)
        if not text:
            continue
        lower = text.lower()
        if any(k in lower for k in ("telkomsel", "telkom", "indosat", "ioh", "xl", "smartfren")):
            return normalize_vendor(text)
    # Fallback to standard col 11 (index 10) if non-empty and not GBR/T/C/BCA
    if len(vals) > 10:
        fallback = clean_text(vals[10])
        if fallback and fallback.upper() not in {"GBR", "VSAT", "T", "C", "BCA"}:
            return normalize_vendor(fallback)
    return None


def select_data_sheet(wb: openpyxl.Workbook) -> str:
    """Pick the primary memo data sheet, ignoring scratch sheets like 'GBR'."""
    non_gbr = [name for name in wb.sheetnames if name.strip().upper() != "GBR"]
    if not non_gbr:
        return wb.sheetnames[0]
    for name in non_gbr:
        ws = wb[name]
        for r in range(1, min(ws.max_row + 1, 8)):
            for c in range(1, min(ws.max_column + 1, 5)):
                val = clean_text(ws.cell(r, c).value).lower()
                if "permohonan" in val or "tanggal" in val or "no. memo" in val:
                    return name
    return non_gbr[0]


def parse_memo_excel(source: str | BinaryIO, filename: str = "") -> dict[str, Any]:
    """Parse one Memo Excel file and extract GBR items for Instalasi, Relokasi, and Dismantle."""
    wb = openpyxl.load_workbook(source, data_only=True)
    sheet_name = select_data_sheet(wb)
    ws = wb[sheet_name]

    max_col = max(ws.max_column, 14)
    rows = [
        [ws.cell(r, c).value for c in range(1, max_col + 1)]
        for r in range(1, ws.max_row + 1)
    ]

    memo_date_raw = sheet_name
    memo_no = ""
    for vals in rows[:8]:
        for v in vals[:4]:
            text = clean_text(v)
            if not text:
                continue
            m_date = re.search(r"tanggal\s*:\s*(.+)", text, re.IGNORECASE)
            if m_date:
                memo_date_raw = m_date.group(1).strip()
            m_no = re.search(r"no\.?\s*memo\s*:\s*(.+)", text, re.IGNORECASE)
            if m_no:
                memo_no = m_no.group(1).strip()

    if memo_date_raw == sheet_name and filename:
        # Try extracting date from filename if sheet name didn't have one
        if not re.search(r"\d{1,2}\s+[A-Za-z]+\s+\d{4}", memo_date_raw):
            m_fn = re.search(r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})", filename)
            if m_fn:
                memo_date_raw = m_fn.group(1)

    memo_date, sort_key = normalize_memo_date(memo_date_raw)

    items: list[dict[str, Any]] = []
    section: str | None = None

    for idx, vals in enumerate(rows):
        c1 = clean_text(vals[0])
        non_empty = [clean_text(v) for v in vals if clean_text(v)]
        if len(non_empty) == 1 and idx >= 4:
            cl = c1.lower()
            if "instalasi" in cl:
                section = "Instalasi"
                continue
            if "relokasi" in cl:
                section = "Relokasi"
                continue
            if "pencabutan" in cl or "dismantle" in cl:
                section = "Dismantle"
                continue
            if "relayout" in cl:
                section = "Relayout"
                continue
            if "pembatalan" in cl:
                section = "Pembatalan"
                continue
            if "survey" in cl:
                section = "Survey"
                continue

        if section not in ("Instalasi", "Relokasi", "Dismantle"):
            continue

        # Check Komunikasi / Instalasi columns (indices 7..10, covering slight column shifts)
        comm_tokens = [clean_text(v).upper() for v in vals[7:11] if clean_text(v)]
        if "GBR" not in comm_tokens:
            continue

        vendor = detect_vendor_in_row(vals, start_col_idx=8) or "Lainnya"

        if section == "Relokasi":
            prev_vals = rows[idx - 1] if idx > 0 else [None] * max_col
            next_vals = rows[idx + 1] if idx + 1 < len(rows) else [None] * max_col
            lokasi_lama = clean_text(prev_vals[1])
            alamat_lama = clean_text(prev_vals[3])
            lokasi_baru = clean_text(next_vals[1])
            alamat_baru = clean_text(next_vals[3])
            wsid = clean_text(prev_vals[7]) or clean_text(next_vals[7])
            if not lokasi_lama and not alamat_lama:
                continue
            items.append({
                "category": "Relokasi",
                "vendor": vendor,
                "lokasi": lokasi_lama,
                "alamat": alamat_lama,
                "alamat_lama": alamat_lama,
                "lokasi_baru": lokasi_baru,
                "alamat_baru": alamat_baru,
                "tanggal_memo": memo_date,
                "sort_date": list(sort_key),
                "row_order": idx,
                "wsid": wsid,
                "memo_no": memo_no,
                "source_file": filename,
            })
        else:
            lokasi = clean_text(vals[1])
            alamat = clean_text(vals[3])
            wsid = clean_text(vals[7])
            if not lokasi and not alamat:
                continue
            items.append({
                "category": section,
                "vendor": vendor,
                "lokasi": lokasi,
                "alamat": alamat,
                "alamat_lama": "",
                "lokasi_baru": "",
                "alamat_baru": "",
                "tanggal_memo": memo_date,
                "sort_date": list(sort_key),
                "row_order": idx,
                "wsid": wsid,
                "memo_no": memo_no,
                "source_file": filename,
            })

    # Number exact duplicate (category, vendor, lokasi, alamat) within the same memo
    # e.g., PAMERAN INTERFOOD NICE PIK -> PAMERAN INTERFOOD NICE PIK 1, ... 2
    dup_groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        key = (item["category"], item["vendor"], item["lokasi"], item["alamat"])
        dup_groups[key].append(item)
    for group in dup_groups.values():
        if len(group) > 1:
            for n, item in enumerate(group, start=1):
                item["lokasi"] = f"{item['lokasi']} {n}"

    wb.close()
    return {
        "filename": filename,
        "sheet_name": sheet_name,
        "memo_date": memo_date,
        "sort_date": list(sort_key),
        "memo_no": memo_no,
        "items": items,
    }


def parse_multiple_memos(file_entries: list[tuple[str | BinaryIO, str]]) -> dict[str, Any]:
    """Parse multiple Excel memos, sort items chronologically, and detect report period."""
    all_items: list[dict[str, Any]] = []
    parsed_files: list[dict[str, Any]] = []
    period_counter: Counter[str] = Counter()

    for source, filename in file_entries:
        res = parse_memo_excel(source, filename=filename)
        parsed_files.append({
            "filename": res["filename"],
            "sheet_name": res["sheet_name"],
            "memo_date": res["memo_date"],
            "memo_no": res["memo_no"],
            "gbr_count": len(res["items"]),
        })
        sort_date = res["sort_date"]
        if sort_date[0] != 9999 and 1 <= sort_date[1] <= 12:
            period_label = f"{INDONESIAN_MONTHS[sort_date[1] - 1]} {sort_date[0]}"
            period_counter[period_label] += 1
        all_items.extend(res["items"])

    # Sort chronologically by memo date, then original row order
    all_items.sort(key=lambda it: (tuple(it.get("sort_date", [9999, 99, 99])), it.get("row_order", 0)))

    now = datetime.now()
    default_period = f"{INDONESIAN_MONTHS[now.month - 1]} {now.year}"
    report_period = period_counter.most_common(1)[0][0] if period_counter else default_period

    return {
        "files": parsed_files,
        "items": all_items,
        "report_period": report_period,
        "letter_month": INDONESIAN_MONTHS[now.month - 1],
        "letter_year": now.year,
    }


def group_spk_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group items by (category, vendor) in canonical order."""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        grouped[(item["category"], item["vendor"])].append(item)

    result = []
    # Canonical ordering: Instalasi, Relokasi, Dismantle; then Indosat, Telkomsel, others
    def sort_group_key(kv):
        cat, vendor = kv[0]
        cat_idx = CATEGORY_ORDER.index(cat) if cat in CATEGORY_ORDER else 99
        vendor_order = {"Telkomsel": 0, "Indosat": 1}.get(vendor, 2)
        return (cat_idx, vendor_order, vendor)

    for (cat, vendor), group_items in sorted(grouped.items(), key=sort_group_key):
        result.append({
            "category": cat,
            "vendor": vendor,
            "count": len(group_items),
            "items": group_items,
        })
    return result
