#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

# The pinned dependencies require Python 3.10+; 3.12 is recommended.
PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
    for candidate in python3.12 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 python3; do
        if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(not ((3, 10) <= sys.version_info < (3, 14)))' 2>/dev/null; then
            PYTHON_BIN="$candidate"
            break
        fi
    done
fi
if [[ -z "$PYTHON_BIN" ]]; then
    echo 'Python 3.10–3.13 is required. On macOS run: brew install python@3.12 tesseract' >&2
    exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
    "$PYTHON_BIN" -m venv .venv
fi
if ! .venv/bin/python -c 'import sys; sys.exit(not ((3, 10) <= sys.version_info < (3, 14)))'; then
    echo 'The existing .venv uses an unsupported Python. Rename it and run this script again.' >&2
    exit 1
fi
.venv/bin/python -m pip install -r requirements.txt

cd "$PROJECT_DIR/webapp"
"$PROJECT_DIR/.venv/bin/python" - <<'PY'
import subprocess
from webdata.config import Config
try:
    subprocess.run([Config.TESSERACT_CMD_PATH, '--version'], check=True, capture_output=True)
except (OSError, subprocess.CalledProcessError):
    raise SystemExit('Tesseract is unavailable. Run: brew install tesseract\nOr set TESSERACT_CMD_PATH in .env.')
from webdata import create_app, db
app = create_app()
with app.app_context():
    # Create missing tables on first run; preserve existing records and schema.
    db.create_all()
print(f'Application ready at http://localhost:{Config.PORT}')
PY
exec "$PROJECT_DIR/.venv/bin/python" app.py
