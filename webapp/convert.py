import json
import re


FIELDS_TO_CONVERT = [
    "MIN",
    "MAX",
    "MEAN",
    "95TH_PERCENT",
]


def convert_to_kbps(value):
    """
    Convert:
        34.67 b/s   -> 0.03467
        918.72 kb/s -> 918.72
        26.27 Mb/s  -> 26270
        1.5 Gb/s    -> 1500000

    Returns float.
    """

    if value is None:
        return None

    value = value.strip()

    match = re.match(
        r'^([\d.]+)\s*(b/s|kb/s|Mb/s|Gb/s)$',
        value,
        re.IGNORECASE
    )

    if not match:
        raise ValueError(f"Unknown bandwidth format: {value}")

    number = float(match.group(1))
    unit = match.group(2).lower()

    if unit == "b/s":
        return number / 1000

    elif unit == "kb/s":
        return number

    elif unit == "mb/s":
        return number * 1000

    elif unit == "gb/s":
        return number * 1000000

    raise ValueError(f"Unsupported unit: {unit}")


def convert_json(data):
    for row in data:
        for field in FIELDS_TO_CONVERT:
            if field in row:
                row[field] = round(convert_to_kbps(row[field]), 3)

    return data


def main():
    input_file = "bandwidth_data.json"
    output_file = "output.json"

    with open(input_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    converted = convert_json(data)

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(converted, f, indent=2)

    print(f"Converted {len(converted)} records.")
    print(f"Saved to {output_file}")


if __name__ == "__main__":
    main()