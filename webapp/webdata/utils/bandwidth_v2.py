"""Read Grafana bandwidth charts independently, preserving missing-data results.

The PDF title lists branches alphabetically, not in chart order. Always read
identity from the chart itself. Native embedded images avoid page-resampling
artifacts; OCR is limited to the title and table rather than graph axis labels.
"""
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO

import fitz
import pytesseract
from PIL import Image, ImageOps

from webdata.config import Config

FIELDS = ('MIN', 'MAX', 'MEAN', '95TH_PERCENT')
WIB = timezone(timedelta(hours=7))
TIMEZONES = {'UTC': timezone.utc, 'GMT': timezone.utc, 'WIB': WIB,
             'WITA': timezone(timedelta(hours=8)), 'WIT': timezone(timedelta(hours=9))}
RATE = re.compile(r'(\d+(?:[.,]\d+)?)\s*([kmgt]?b\s*(?:/|i)?\s*s)', re.I)
CSV_FIELDS = ['SOURCE_FILE', 'PAGE', 'BRANCH_CODE', 'START_TIME', 'END_TIME',
              'MIN (kbps)', 'MAX (kbps)', 'MEAN (kbps)', '95TH_PERCENT (kbps)',
              'STATUS', 'DETAILS']


def parse_datetime_range(text):
    match = re.search(r'Datetime range:\s*(.*?)\s+to\s+([^\n]+)', text, re.I)
    if not match:
        raise ValueError('Datetime range is missing from the PDF header.')

    def parse(value):
        parts = value.strip().split()
        if len(parts) != 6 or parts[-2] not in TIMEZONES:
            raise ValueError(f'Unsupported report date: {value}')
        # Month names in these reports are English, independent of OS locale.
        months = {name: index for index, name in enumerate(
            ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'), 1)}
        hour, minute, second = map(int, parts[3].split(':'))
        dt = datetime(int(parts[5]), months[parts[1]], int(parts[2]), hour, minute, second,
                      tzinfo=TIMEZONES[parts[4]])
        return dt.astimezone(WIB)

    start, end = map(parse, match.groups())
    if end < start:
        raise ValueError('Report end time precedes start time.')
    return start.strftime('%Y-%m-%d %H:%M:%S'), end.strftime('%Y-%m-%d %H:%M:%S')


def parse_branch_codes(text):
    match = re.search(r'Cabang[^\n]*\(([^)]+)\)', text, re.I)
    if not match:
        raise ValueError('Branch codes are missing from the PDF title.')
    codes = [code.strip().upper() for code in match[1].split(',')]
    if not all(re.fullmatch(r'[A-Z0-9]+', code) for code in codes):
        raise ValueError('Invalid branch codes in the PDF title.')
    return codes


def normalize_unit(unit):
    unit = re.sub(r'\s+', '', unit).lower().replace('bis', 'b/s')
    unit = unit.replace('bs', 'b/s')
    return {'b/s': 'b/s', 'kb/s': 'kb/s', 'mb/s': 'Mb/s',
            'gb/s': 'Gb/s', 'tb/s': 'Tb/s'}[unit]


def convert_to_kbps(value):
    if value is None or value == '':
        return None
    match = RATE.fullmatch(str(value).strip())
    if not match:
        raise ValueError(f'Unknown bandwidth format: {value}')
    unit = normalize_unit(match[2]).lower()
    multiplier = {'b/s': '.001', 'kb/s': '1', 'mb/s': '1000',
                  'gb/s': '1000000', 'tb/s': '1000000000'}[unit]
    return float(Decimal(match[1].replace(',', '.')) * Decimal(multiplier))


def parse_bandwidth_stats(text):
    matches = RATE.findall(text)
    if len(matches) != 4:
        return None
    # Grafana displays these fields to two decimals. A missing decimal point
    # must trigger another OCR attempt, not silently multiply a value by 100.
    if any('.' not in number and ',' not in number and number != '0'
           for number, _ in matches):
        return None
    stats = {key: f"{number.replace(',', '.')} {normalize_unit(unit)}"
             for key, (number, unit) in zip(FIELDS, matches)}
    low, high, mean, percentile = [convert_to_kbps(stats[key]) for key in FIELDS]
    if not (low <= mean <= high and low <= percentile <= high):
        return None
    return stats


def _ocr(image, box, scale=4, psm=7):
    width, height = image.size
    crop = image.crop(tuple(round(coord * size) for coord, size in
                            zip(box, (width, height, width, height))))
    crop = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
    crop = ImageOps.expand(crop, border=20, fill='white')
    return pytesseract.image_to_string(crop, config=f'--psm {psm}', timeout=30).strip()


def _read_chart(image, expected_codes):
    def identify(title):
        match = re.search(r'tilization\s*([A-Z0-9]+)\b', title, re.I)
        return match[1].upper() if match and match[1].upper() in expected_codes else None

    title = _ocr(image, (0, 0, .65, .085), scale=3)
    code = identify(title)
    if code is None:
        title = _ocr(image, (0, 0, .75, .10), psm=6)
        code = identify(title)
    if code is None:
        raise ValueError(f'Could not identify the chart branch from its title: {title}')
    text = _ocr(image, (.62, .932, .993, .982))
    stats = parse_bandwidth_stats(text)
    if stats:
        return code, stats, 'ok', ''
    center = _ocr(image, (.3, .4, .7, .7), scale=2, psm=6)
    if re.search(r'\bno\s+data\b', center, re.I):
        return code, dict.fromkeys(FIELDS), 'no_data', 'The source chart says "No data".'
    # Retry this chart even when another chart on the page succeeded.
    for scale, box, psm in ((3, (.60, .929, 1, .989), 7),
                            (4, (0, .89, 1, 1), 6)):
        text = _ocr(image, box, scale=scale, psm=psm)
        stats = parse_bandwidth_stats(text)
        if stats:
            return code, stats, 'ok', ''
    stats = _retry_stats_words(image)
    if stats:
        return code, stats, 'ok', ''
    return code, dict.fromkeys(FIELDS), 'error', f'Could not reliably read all four statistics. OCR: {text}'


def _retry_stats_words(image):
    """Isolate tokens whose decimal point vanished during full-row OCR.

    Re-read the pixels, never insert a decimal based on an assumed magnitude.
    Grafana's narrow '17.10' is one example that needs this smaller crop.
    """
    width, height = image.size
    row = image.crop((round(width * .62), round(height * .932),
                      round(width * .993), round(height * .982)))
    data = pytesseract.image_to_data(row.resize((row.width * 3, row.height * 3)),
        config='--psm 7', output_type=pytesseract.Output.DICT, timeout=30)
    words = []
    for index, word in enumerate(data['text']):
        if not word.strip():
            continue
        if re.search(r'\d{2,}', word) and not re.search(r'[.,]', word):
            left = max(0, int(data['left'][index] / 3) - 2)
            right = min(row.width, int((data['left'][index] + data['width'][index]) / 3) + 3)
            for scale in (3, 5):
                crop = row.crop((left, 0, right, row.height))
                crop = ImageOps.expand(crop.resize((crop.width * scale, crop.height * scale)), border=20, fill='white')
                corrected = pytesseract.image_to_string(crop, config='--psm 7', timeout=30).strip()
                if re.search(r'\d+[.,]\d{2}\b', corrected):
                    word = corrected
                    break
        words.append(word)
    return parse_bandwidth_stats(' '.join(words))


def extract_from_pdf(pdf_path):
    """Return one row per expected branch/page, including no_data/error rows.

    START_TIME and END_TIME are normalized to WIB. Rates retain source units;
    csv_row() converts them to numeric kbps without discarding small values.
    Invalid headers/files raise ValueError. OCR failures remain visible as rows.
    """
    pytesseract.pytesseract.tesseract_cmd = Config.TESSERACT_CMD_PATH
    results = []
    with fitz.open(pdf_path) as doc:
        if doc.needs_pass or not len(doc):
            raise ValueError('The PDF is empty or password protected.')
        for page_number, page in enumerate(doc, 1):
            text = page.get_text()
            try:
                start, end = parse_datetime_range(text)
                expected_codes = parse_branch_codes(text)
            except (ValueError, KeyError) as exc:
                raise ValueError(f'Page {page_number}: {exc}') from exc
            found = {}
            problems = []
            images = sorted(page.get_image_info(xrefs=True), key=lambda info: (info['bbox'][1], info['bbox'][0]))
            for info in images:
                if info['width'] < 500 or info['height'] < 200:
                    continue
                try:
                    if info['xref']:
                        image_data = doc.extract_image(info['xref'])['image']
                    else:
                        image_data = page.get_pixmap(clip=fitz.Rect(info['bbox']), dpi=200).tobytes('png')
                    with Image.open(BytesIO(image_data)) as original:
                        code, stats, status, details = _read_chart(original.convert('RGB'), expected_codes)
                    if code in found:
                        found[code] = (dict.fromkeys(FIELDS), 'error', 'Multiple charts identified as the same branch.')
                    else:
                        found[code] = (stats, status, details)
                except (ValueError, RuntimeError) as exc:
                    problems.append(str(exc))
            for code in expected_codes:
                stats, status, details = found.get(code, (dict.fromkeys(FIELDS), 'error',
                    '; '.join(problems) or 'No readable chart image was found for this branch.'))
                results.append({'PAGE': page_number, 'BRANCH_CODE': code,
                                'START_TIME': start, 'END_TIME': end, **stats,
                                'STATUS': status, 'DETAILS': details})
    return results


def csv_row(record):
    result = {key: record.get(key, '') for key in CSV_FIELDS if key not in {f'{field} (kbps)' for field in FIELDS}}
    for field in FIELDS:
        result[f'{field} (kbps)'] = convert_to_kbps(record[field])
    return result
