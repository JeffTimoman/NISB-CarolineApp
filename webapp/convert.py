"""Convert the extractor's JSON rate fields to numeric kbps, preserving blanks."""
import argparse
import json
from pathlib import Path

from webdata.utils.bandwidth_v2 import FIELDS as FIELDS_TO_CONVERT, convert_to_kbps


def convert_json(data):
    return [{**row, **{field: convert_to_kbps(row[field])
                      for field in FIELDS_TO_CONVERT if field in row}}
            for row in data]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', nargs='?', type=Path, default=Path(__file__).parent / 'bandwidth_data.json')
    parser.add_argument('--output', type=Path, default=Path(__file__).parent / 'output.json')
    args = parser.parse_args()
    converted = convert_json(json.loads(args.input.read_text(encoding='utf-8')))
    args.output.write_text(json.dumps(converted, indent=2), encoding='utf-8')
    print(f'Converted {len(converted)} records. Saved to {args.output}')


if __name__ == '__main__':
    main()
