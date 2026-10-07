"""Run real OCR against every PDF in local report ZIPs (including duplicates).

Example: .venv/bin/python tests/validate_reports.py webapp/hilang.zip webapp/September.zip
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'webapp'))
from webdata.utils.bandwidth_v2 import extract_from_pdf


def check_file(item):
    archive, name, path = item
    try:
        rows = extract_from_pdf(path)
        return archive, name, Counter(row['STATUS'] for row in rows), [row['DETAILS'] for row in rows if row['STATUS'] == 'error']
    except Exception as exc:
        return archive, name, Counter(error=1), [str(exc)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', nargs='+', type=Path)
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    summaries, file_counts, errors = {}, Counter(), []
    with TemporaryDirectory() as temporary:
        items = []
        for index, archive in enumerate(args.archives):
            key = str(archive)
            summaries[key] = Counter()
            with ZipFile(archive) as z:
                for number, info in enumerate(z.infolist()):
                    if info.filename.lower().endswith('.pdf') and not info.filename.startswith('__MACOSX/'):
                        # Never trust ZIP paths or collapse equal basenames.
                        path = Path(temporary) / f'{index}-{number}.pdf'
                        path.write_bytes(z.read(info))
                        items.append((key, info.filename, str(path)))
                        file_counts[key] += 1
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            for archive, name, counts, issues in pool.map(check_file, items):
                summaries[archive].update(counts)
                errors.extend(f'{archive}: {name}: {issue}' for issue in issues)
    for archive, counts in summaries.items():
        print(f'{archive}: {file_counts[archive]} PDFs, {sum(counts.values())} rows, {dict(counts)}')
        if not file_counts[archive]:
            errors.append(f'{archive}: No PDFs found')
    for error in errors:
        print(error, file=sys.stderr)
    return bool(errors)


if __name__ == '__main__':
    raise SystemExit(main())
