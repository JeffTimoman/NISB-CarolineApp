"""CLI for the same new-format extractor used by web menu 2.

Usage: python expo.py path/to/reports --output bandwidth_data.json
Directories are scanned recursively. Missing source data and OCR errors are
included as rows with STATUS and DETAILS, so they cannot disappear silently.
"""
import argparse
import json
from collections import Counter
from pathlib import Path

from webdata.utils.bandwidth_v2 import extract_from_pdf


def extract_from_directory(pdf_dir):
    results = []
    for path in sorted(Path(pdf_dir).rglob('*')):
        if path.suffix.lower() == '.pdf':
            results.extend(dict(row, SOURCE_FILE=str(path.relative_to(pdf_dir)))
                           for row in extract_from_pdf(path))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', nargs='?', type=Path, default=Path(__file__).parent / 'pdf')
    parser.add_argument('--output', type=Path, default=Path(__file__).parent / 'bandwidth_data.json')
    args = parser.parse_args()
    if args.target.is_dir():
        records = extract_from_directory(args.target)
    elif args.target.is_file():
        records = [dict(row, SOURCE_FILE=args.target.name) for row in extract_from_pdf(args.target)]
    else:
        parser.error(f'No PDF file or directory found: {args.target}')
    args.output.write_text(json.dumps(records, indent=2), encoding='utf-8')
    print(f'Saved {len(records)} records to {args.output}')
    print(dict(Counter(row['STATUS'] for row in records)))
    return 1 if any(row['STATUS'] == 'error' for row in records) else 0


if __name__ == '__main__':
    raise SystemExit(main())
