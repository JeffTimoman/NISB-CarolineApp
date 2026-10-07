"""Configuration shared by the web app, OCR workers, and command-line tools."""
import os
import shutil
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

APP_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = APP_ROOT.parent
DOTENV_PATH = PROJECT_ROOT / '.env'
# Resolve independently of the directory used to launch Flask. Shell overrides win.
load_dotenv(DOTENV_PATH)
_env_file = dotenv_values(DOTENV_PATH)


def tesseract_command():
    configured = os.environ.get('TESSERACT_CMD_PATH')
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute() and path.parent != Path('.'):
            path = PROJECT_ROOT / path
        return str(path)
    bundled = APP_ROOT / 'Tesseract-OCR' / 'tesseract.exe'
    if os.name == 'nt' and bundled.is_file():
        return str(bundled)
    command = shutil.which('tesseract')
    if command:
        return command
    for prefix in ('/opt/homebrew/bin', '/usr/local/bin'):
        candidate = Path(prefix) / 'tesseract'
        if candidate.is_file():
            return str(candidate)
    return 'tesseract'


class Config:
    PDF_FOLDER_PATH = os.environ.get('PDF_FOLDER_PATH', 'pdf')
    CSV_FOLDER_PATH = os.environ.get('CSV_FOLDER_PATH', 'csv')
    TEMP_FOLDER = os.environ.get('TEMP_FOLDER', 'temp')
    EXCEL_FOLDER_PATH = os.environ.get('EXCEL_FOLDER_PATH', 'excel')
    PORT = int(os.environ.get('PORT', '9090'))
    DEBUG = os.environ.get('DEBUG', 'false').strip().lower() in {'true', '1', 'yes', 'on'}
    SQLALCHEMY_DATABASE_URI = os.environ.get('DB_URI', 'sqlite:///web.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # USER is normally the macOS login name. Keep compatibility with the old
    # .env key without letting that OS variable replace the application's name.
    USER = os.environ.get('APP_USER') or _env_file.get('USER') or 'Oline'
    TESSERACT_CMD_PATH = tesseract_command()
    SECRET_KEY = os.environ.get('SECRET_KEY', 'change-me-in-production')
