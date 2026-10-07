# Caroline App

The existing Summary Bandwith form processes the old reports. **Summary Bandwidth - BCAF 2** on Home processes the new Grafana reports using the same extractor as `webapp/expo.py`.

## Run on macOS

The dependencies require Python 3.10–3.13; Python 3.12 is recommended. One-time setup:

```sh
brew install python@3.12 tesseract
```

From the project folder:

```sh
./runapp.sh
```

Open <http://localhost:9090>. The script creates `.venv`, installs requirements, checks Tesseract, creates missing database tables, and starts Flask. It also works when invoked by absolute path from another directory. Stop it with Ctrl+C. Set `PYTHON_BIN` to use a different supported Python executable when creating the environment.

The Windows launcher remains `runapp.bat`, using the existing `appEnv` environment and bundled `webapp/Tesseract-OCR/tesseract.exe`.

## Configuration

Settings load from `.env` beside `requirements.txt`, regardless of the launch directory. Existing shell settings take precedence. See `.env.example` for supported settings.

- `APP_USER` controls the greeting; the old `.env` key `USER` is still supported. macOS's login-name variable `USER` no longer overrides it.
- `PORT` is parsed as an integer and `DEBUG=False` now actually disables debug mode.
- `DB_URI` controls the database. The default SQLite database is in Flask's `webapp/instance` directory.
- PDF, CSV and temporary folder settings are relative to `webapp/webdata/static`, or may be absolute paths.
- `TESSERACT_CMD_PATH` is optional. Windows uses the bundled executable; Mac/Linux use native Tesseract. Explicit relative paths are resolved from the project root.

## New report workflow

1. Unzip your reports locally.
2. On Home, find **Summary Bandwidth - BCAF 2** below the original bandwidth card, select multiple PDFs, and click **Generate CSV** (50 MB total request limit).
3. Open the result to download the CSV/combined source PDF and review row status. Results also appear in the existing **Summary Bandwith History** with names beginning `Summary Bandwith 2`.

CSV columns include source filename, page, branch, start/end times, Min/Max/Mean/95th-percentile values, status, and details. Numeric rates use **kbps**, including fractional values below 1 kbps. All report times are converted to **WIB (UTC+07:00)**. The UTF-8 BOM helps Windows Excel open the CSV.

- `ok`: all four statistics were read and passed range checks.
- `no_data`: the source chart explicitly says “No data”; values stay blank, not zero.
- `error`: the chart/header could not be read reliably; details identify what needs review. Partial results retain these rows and show a warning. A batch with no readable charts returns an error instead of a successful empty CSV.

The extractor reads native embedded chart images, identifies each branch from its own chart title, and OCRs the table separately from axes/graph labels. It retries each failed chart independently. Decimal-loss detection and cropped-word retries prevent values such as `17.10 Mb/s` from silently becoming `1710 Mb/s`. Reports with a different layout or unreadable imagery are flagged for review.

## Command-line experiments

```sh
.venv/bin/python webapp/expo.py /path/to/reports --output /tmp/bandwidth.json
.venv/bin/python webapp/convert.py /tmp/bandwidth.json --output /tmp/bandwidth-kbps.json
```

`expo.py` accepts a PDF or recursively scans a directory. JSON retains source rate units and includes status/details; `convert.py` converts those fields to numeric kbps while preserving missing values.

## Verification

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python tests/validate_reports.py webapp/hilang.zip webapp/September.zip
```

Real-PDF integration tests use the supplied local ZIPs and skip when those archives are absent. Full validation on macOS with Tesseract 5.5.3:

| Archive | PDFs | Data rows | Source “No data” rows | Extraction errors |
| --- | ---: | ---: | ---: | ---: |
| hilang.zip | 49 | 80 | 18 | 0 |
| September.zip | 116 | 203 | 29 | 0 |

`hilang.zip` contains the same JBR/SMD August 14 PDF under two folders; validation counts both entries. No-data rows in these archives are RJB charts with no measurements in the source. The legacy OCR sample, multiple-file browser upload, downloads, history, and Mac launcher were also checked. Windows execution was not available for testing.
