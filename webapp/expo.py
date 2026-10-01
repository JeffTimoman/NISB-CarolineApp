"""
expo.py - PDF Bandwidth Utilization Extractor

Extracts bandwidth utilization data from Grafana-style PDF reports.
Each PDF contains 1 page with up to 2 bandwidth charts (as images).
Uses PyMuPDF for PDF text/image extraction and Tesseract OCR for chart stats.

Output format: JSON array with fields:
  BRANCH_CODE, START_TIME, END_TIME, MIN, MAX, MEAN, 95TH_PERCENT
"""

import os
import re
import json
import fitz  # PyMuPDF
import pytesseract
from PIL import Image
from io import BytesIO
from datetime import datetime

# ─── Configuration ──────────────────────────────────────────────────────────────

# Path to local Tesseract executable (bundled with this project)
TESSERACT_CMD = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "Tesseract-OCR", "tesseract.exe"
)
pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD

# PDF directory
PDF_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pdf")

# DPI for rendering PDF pages to images for OCR
RENDER_DPI = 300


# ─── Helper: Parse datetime from PDF header ─────────────────────────────────────

def parse_datetime_range(header_text):
    """
    Parse the datetime range from the PDF header text block.
    
    Expected format:
      "Datetime range: Fri Jun 19 08:00:00 WIB 2026 to Fri Jun 19 17:00:00 WIB 2026"
    
    Returns:
      (start_time_str, end_time_str) in ISO-like format "YYYY-MM-DD HH:MM:SS"
    """
    pattern = r"Datetime range:\s*(.+?)\s+to\s+(.+)"
    match = re.search(pattern, header_text)
    if not match:
        return None, None

    raw_start = match.group(1).strip()
    raw_end = match.group(2).strip()

    def parse_wib_datetime(s):
        """Parse 'Fri Jun 19 08:00:00 WIB 2026' -> datetime object"""
        # Remove WIB timezone marker for parsing
        s_clean = s.replace(" WIB ", " ")
        # Format: "Fri Jun 19 08:00:00 2026"
        try:
            dt = datetime.strptime(s_clean, "%a %b %d %H:%M:%S %Y")
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            return s  # Return raw if parsing fails

    return parse_wib_datetime(raw_start), parse_wib_datetime(raw_end)


# ─── Helper: Parse branch codes from PDF title ──────────────────────────────────

def parse_branch_codes(title_text):
    """
    Parse branch codes from the PDF title block.
    
    Expected format:
      "[PJTI] Cabang BCAF (ISM, VTR) 1/1"
    
    Returns:
      List of branch codes, e.g. ["VTR", "ISM"]
    """
    # Extract the codes inside parentheses
    paren_match = re.search(r"\(([^)]+)\)", title_text)
    if not paren_match:
        return []
    
    codes_str = paren_match.group(1)
    codes = [c.strip() for c in codes_str.split(",")]
    return codes


# ─── Helper: Extract bandwidth stats via OCR on a chart region ───────────────────

def extract_bandwidth_from_chart_region(page_image, region_top_ratio, region_bottom_ratio, page_width, page_height):
    """
    Crop a specific vertical region of the rendered page image and 
    use OCR to extract the bandwidth statistics line.
    
    The stats line at the bottom of each chart looks like:
      "Bandwidth     2.20 kb/s  26.27 Mb/s  918.72 kb/s  4.63 Mb/s"
                     ^Min       ^Max         ^Mean        ^95th%
    
    We target the bottom portion of each chart region where the stats table is.
    
    Returns:
      dict with keys: MIN, MAX, MEAN, 95TH_PERCENT (as strings with units)
      or None if extraction fails
    """
    # Crop the stats region (the bottom part of each chart where Name/Bandwidth row is)
    crop_top = int(page_height * region_top_ratio)
    crop_bottom = int(page_height * region_bottom_ratio)
    
    stats_region = page_image.crop((0, crop_top, page_width, crop_bottom))
    
    # Run OCR on the cropped region
    ocr_text = pytesseract.image_to_string(stats_region)
    
    return parse_bandwidth_stats(ocr_text)


def parse_bandwidth_stats(ocr_text):
    """
    Parse bandwidth statistics from OCR text.
    
    Looks for a line starting with "Bandwidth" followed by 4 values with units.
    Example OCR output:
      "== Bandwidth    2.20kb/s  26.27Mb/s  918.72kb/s  4.63 Mb/s"
    
    Returns:
      dict with keys: MIN, MAX, MEAN, 95TH_PERCENT
    """
    # Clean up common OCR artifacts
    text = ocr_text.replace(",", ".")  # OCR sometimes reads . as ,
    
    # Pattern to match bandwidth values with units (e.g., "2.20 kb/s", "26.27Mb/s")
    # Units can be: b/s, kb/s, Mb/s, Gb/s (case-insensitive due to OCR)
    value_unit_pattern = r"(\d+\.?\d*)\s*([bBkKmMgG]?[bB]?/?[sS])"
    
    # Find the line containing "Bandwidth" followed by stats
    for line in text.split("\n"):
        if "andwidth" in line or "Bandwidth" in line.strip():
            # Skip if this is just a label like "Bandwidth Utilization VTR"
            if "tilization" in line or "Utilization" in line:
                continue
            
            # Find all value+unit pairs in this line
            matches = re.findall(value_unit_pattern, line)
            if len(matches) >= 4:
                return {
                    "MIN": f"{matches[0][0]} {normalize_unit(matches[0][1])}",
                    "MAX": f"{matches[1][0]} {normalize_unit(matches[1][1])}",
                    "MEAN": f"{matches[2][0]} {normalize_unit(matches[2][1])}",
                    "95TH_PERCENT": f"{matches[3][0]} {normalize_unit(matches[3][1])}"
                }
    
    return None


def normalize_unit(raw_unit):
    """
    Normalize OCR-read bandwidth units to a clean format.
    Handles common OCR misreads.
    """
    u = raw_unit.strip().lower().replace(" ", "")
    
    if u in ("b/s", "bs"):
        return "b/s"
    elif u in ("kb/s", "kbs", "kbis"):
        return "kb/s"
    elif u in ("mb/s", "mbs", "mbis"):
        return "Mb/s"
    elif u in ("gb/s", "gbs", "gbis"):
        return "Gb/s"
    else:
        return raw_unit  # Return as-is if unrecognized


# ─── Helper: Smarter OCR extraction using word-level positions ───────────────────

def extract_bandwidth_stats_positioned(page_image):
    """
    Use Tesseract's word-level position data to precisely locate and extract
    bandwidth statistics from the full page image.
    
    Strategy:
    1. Find all "Bandwidth Utilization XXX" headers -> get branch code + Y position
    2. Find the stats row "Bandwidth" (not "Utilization") that has numeric data
    3. Extract the 4 values on the same Y-level as that stats row
    
    Returns:
      List of (branch_code, stats_dict) tuples
    """
    data = pytesseract.image_to_data(page_image, output_type=pytesseract.Output.DICT)
    n = len(data["text"])
    
    # Collect all words with their positions
    words = []
    for i in range(n):
        text = data["text"][i].strip()
        if text:
            words.append({
                "text": text,
                "left": data["left"][i],
                "top": data["top"][i],
                "width": data["width"][i],
                "height": data["height"][i],
                "conf": data["conf"][i],
                "idx": i
            })
    
    # Step 1: Find "Bandwidth Utilization XXX" headers
    utilization_headers = []
    for i, w in enumerate(words):
        if "tilization" in w["text"] or w["text"] == "Utilization":
            # The word before should be "Bandwidth" and after should be the branch code
            # Check the next word for the branch code
            if i + 1 < len(words):
                next_word = words[i + 1]
                # Branch code should be on roughly the same Y level
                if abs(next_word["top"] - w["top"]) < 30:
                    branch_code = next_word["text"]
                    utilization_headers.append({
                        "branch_code": branch_code,
                        "y": w["top"],
                    })
    
    # Step 2: Find stats rows - "Bandwidth" word followed by numeric values
    # Filter out: (a) "Bandwidth Utilization" headers, (b) vertical Y-axis labels
    # The Y-axis "Bandwidth" labels are at X ~92-114 and have NO numeric data on same line
    # The stats "Bandwidth" rows are at X ~165 and HAVE numeric data (kb/s, Mb/s) on same line
    stats_rows = []
    for i, w in enumerate(words):
        # Look for standalone "Bandwidth" that is NOT part of "Bandwidth Utilization"
        if w["text"] in ("Bandwidth", "andwidth"):
            # Check if the next word is "Utilization" - if so, skip (it's a header)
            is_header = False
            for j in range(i + 1, min(i + 3, len(words))):
                if abs(words[j]["top"] - w["top"]) < 30 and ("tilization" in words[j]["text"] or words[j]["text"] == "Utilization"):
                    is_header = True
                    break
            
            if not is_header:
                # Collect all words on roughly the same Y level to the right
                row_words = []
                for other_w in words:
                    if abs(other_w["top"] - w["top"]) < 20 and other_w["left"] > w["left"]:
                        row_words.append(other_w)
                
                # Only consider this a valid stats row if it has numeric data
                # (filters out vertical Y-axis "Bandwidth" labels that have no data)
                has_numeric = any(
                    re.search(r"\d+\.?\d*", rw["text"]) for rw in row_words
                )
                if not has_numeric or len(row_words) < 2:
                    continue
                
                # Sort by X position
                row_words.sort(key=lambda x: x["left"])
                row_text = " ".join([rw["text"] for rw in row_words])
                
                stats_rows.append({
                    "y": w["top"],
                    "text": row_text,
                    "words": row_words
                })
    
    # Step 3: Match each utilization header to its nearest stats row below it
    results = []
    used_rows = set()  # Prevent double-matching the same stats row
    
    for header in utilization_headers:
        # Find the stats row that is below this header and closest to it
        best_row = None
        best_row_idx = None
        best_distance = float("inf")
        for idx, row in enumerate(stats_rows):
            if idx in used_rows:
                continue
            distance = row["y"] - header["y"]
            if distance > 0 and distance < best_distance:
                best_distance = distance
                best_row = row
                best_row_idx = idx
        
        if best_row:
            stats = parse_stats_from_words(best_row["words"])
            if stats:
                results.append((header["branch_code"], stats))
                used_rows.add(best_row_idx)
            else:
                # Fallback: try parsing from the concatenated text
                stats = parse_bandwidth_stats_from_row(best_row["text"])
                if stats:
                    results.append((header["branch_code"], stats))
                    used_rows.add(best_row_idx)
    
    return results


def parse_stats_from_words(row_words):
    """
    Parse bandwidth stats from positioned words.
    Expects 4 value+unit pairs in left-to-right order: Min, Max, Mean, 95th%
    """
    # Combine adjacent value+unit words
    value_unit_pattern = r"(\d+\.?\d*)\s*([bBkKmMgG]?[bB]/[sS])"
    
    # Try to find values with units attached (e.g., "2.20kb/s")
    combined_text = " ".join([w["text"].replace(",", ".") for w in row_words])
    matches = re.findall(value_unit_pattern, combined_text)
    
    if len(matches) >= 4:
        return {
            "MIN": f"{matches[0][0]} {normalize_unit(matches[0][1])}",
            "MAX": f"{matches[1][0]} {normalize_unit(matches[1][1])}",
            "MEAN": f"{matches[2][0]} {normalize_unit(matches[2][1])}",
            "95TH_PERCENT": f"{matches[3][0]} {normalize_unit(matches[3][1])}"
        }
    
    # If units are separate words, try a different approach
    # Collect numeric values and unit words in order
    values_with_units = []
    i = 0
    word_texts = [w["text"].replace(",", ".") for w in row_words]
    
    while i < len(word_texts):
        # Check if this word is a number
        num_match = re.match(r"^(\d+\.?\d*)$", word_texts[i])
        if num_match:
            value = num_match.group(1)
            # Check if next word is a unit
            if i + 1 < len(word_texts):
                unit_match = re.match(r"^([bBkKmMgG]?[bB]/?[sS])$", word_texts[i + 1])
                if unit_match:
                    values_with_units.append((value, normalize_unit(unit_match.group(1))))
                    i += 2
                    continue
        
        # Check if value+unit are combined (e.g., "2.20kb/s")
        combined_match = re.match(r"^(\d+\.?\d*)([bBkKmMgG]?[bB]/?[sS])$", word_texts[i])
        if combined_match:
            values_with_units.append((combined_match.group(1), normalize_unit(combined_match.group(2))))
        
        i += 1
    
    if len(values_with_units) >= 4:
        return {
            "MIN": f"{values_with_units[0][0]} {values_with_units[0][1]}",
            "MAX": f"{values_with_units[1][0]} {values_with_units[1][1]}",
            "MEAN": f"{values_with_units[2][0]} {values_with_units[2][1]}",
            "95TH_PERCENT": f"{values_with_units[3][0]} {values_with_units[3][1]}"
        }
    
    return None


def parse_bandwidth_stats_from_row(row_text):
    """
    Fallback parser for the row text.
    """
    text = row_text.replace(",", ".")
    value_unit_pattern = r"(\d+\.?\d*)\s*([bBkKmMgG]?[bB]/?[sS])"
    matches = re.findall(value_unit_pattern, text)
    
    if len(matches) >= 4:
        return {
            "MIN": f"{matches[0][0]} {normalize_unit(matches[0][1])}",
            "MAX": f"{matches[1][0]} {normalize_unit(matches[1][1])}",
            "MEAN": f"{matches[2][0]} {normalize_unit(matches[2][1])}",
            "95TH_PERCENT": f"{matches[3][0]} {normalize_unit(matches[3][1])}"
        }
    return None


# ─── Main extraction function ───────────────────────────────────────────────────

def extract_from_pdf(pdf_path):
    """
    Extract bandwidth utilization data from a single PDF file.
    
    Args:
        pdf_path: Path to the PDF file
    
    Returns:
        List of dicts, each containing:
          BRANCH_CODE, START_TIME, END_TIME, MIN, MAX, MEAN, 95TH_PERCENT
    """
    results = []
    
    doc = fitz.open(pdf_path)
    
    for page_idx in range(len(doc)):
        page = doc[page_idx]
        
        # ── Step 1: Extract embedded text for datetime and branch codes ──
        text_blocks = page.get_text("blocks")
        
        header_text = ""
        title_text = ""
        
        for block in text_blocks:
            block_text = block[4].strip()
            if "Datetime range:" in block_text:
                header_text = block_text
            elif "[PJTI]" in block_text or "Cabang" in block_text:
                title_text = block_text
        
        start_time, end_time = parse_datetime_range(header_text)
        branch_codes = parse_branch_codes(title_text)
        
        # ── Step 2: Render page to image for OCR ──
        pix = page.get_pixmap(dpi=RENDER_DPI)
        img_data = pix.tobytes("png")
        page_image = Image.open(BytesIO(img_data))
        
        # ── Step 3: Use positioned OCR to extract stats ──
        extracted = extract_bandwidth_stats_positioned(page_image)
        
        if extracted:
            for branch_code, stats in extracted:
                # Clean up branch code from OCR artifacts
                clean_code = re.sub(r"[^A-Za-z0-9]", "", branch_code).upper()
                
                results.append({
                    "BRANCH_CODE": clean_code,
                    "START_TIME": start_time,
                    "END_TIME": end_time,
                    "MIN": stats.get("MIN", ""),
                    "MAX": stats.get("MAX", ""),
                    "MEAN": stats.get("MEAN", ""),
                    "95TH_PERCENT": stats.get("95TH_PERCENT", "")
                })
        else:
            # Fallback: try region-based extraction
            # First chart occupies roughly top 45-49% of page
            # Second chart occupies roughly 68-72% of page
            page_w, page_h = page_image.size
            
            regions = [
                (0.44, 0.50),  # First chart stats region
                (0.82, 0.88),  # Second chart stats region
            ]
            
            for i, (top_r, bottom_r) in enumerate(regions):
                if i < len(branch_codes):
                    stats = extract_bandwidth_from_chart_region(
                        page_image, top_r, bottom_r, page_w, page_h
                    )
                    if stats:
                        results.append({
                            "BRANCH_CODE": branch_codes[i],
                            "START_TIME": start_time,
                            "END_TIME": end_time,
                            "MIN": stats.get("MIN", ""),
                            "MAX": stats.get("MAX", ""),
                            "MEAN": stats.get("MEAN", ""),
                            "95TH_PERCENT": stats.get("95TH_PERCENT", "")
                        })
    
    doc.close()
    return results


def extract_from_directory(pdf_dir=None):
    """
    Extract bandwidth utilization data from all PDFs in a directory.
    
    Args:
        pdf_dir: Path to directory containing PDF files (defaults to ./pdf)
    
    Returns:
        List of all extracted records as dicts
    """
    if pdf_dir is None:
        pdf_dir = PDF_DIR
    
    all_results = []
    
    pdf_files = sorted([
        f for f in os.listdir(pdf_dir)
        if f.lower().endswith(".pdf")
    ])
    
    print(f"Found {len(pdf_files)} PDF files in {pdf_dir}")
    
    for i, pdf_file in enumerate(pdf_files, 1):
        pdf_path = os.path.join(pdf_dir, pdf_file)
        print(f"[{i}/{len(pdf_files)}] Processing: {pdf_file}")
        
        try:
            records = extract_from_pdf(pdf_path)
            all_results.extend(records)
            print(f"  > Extracted {len(records)} records")
            for r in records:
                print(f"    {r['BRANCH_CODE']}: Min={r['MIN']}, Max={r['MAX']}, "
                      f"Mean={r['MEAN']}, 95th%={r['95TH_PERCENT']}")
        except Exception as e:
            print(f"  X Error: {e}")
    
    return all_results


# ─── Entry point ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    
    # Accept optional path argument
    if len(sys.argv) > 1:
        target = sys.argv[1]
        if os.path.isfile(target):
            results = extract_from_pdf(target)
        elif os.path.isdir(target):
            results = extract_from_directory(target)
        else:
            print(f"Error: '{target}' is not a valid file or directory")
            sys.exit(1)
    else:
        # Default: process single sample file
        sample_pdf = os.path.join(
            PDF_DIR,
            "Daily Report PJTI BCAF Join Cabang ISM & VTR 19-6-2026.pdf"
        )
        if os.path.exists(sample_pdf):
            print(f"Processing sample: {os.path.basename(sample_pdf)}")
            results = extract_from_pdf(sample_pdf)
        else:
            print("No sample PDF found. Processing all PDFs in directory...")
            results = extract_from_directory()
    
    # Output as JSON
    print("\n" + "=" * 60)
    print("EXTRACTED DATA (JSON):")
    print("=" * 60)
    print(json.dumps(results, indent=2, ensure_ascii=False))
    
    # Also save to file
    output_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bandwidth_data.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"\nSaved to: {output_path}")
