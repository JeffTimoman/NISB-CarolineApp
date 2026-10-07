"""Upload and export new-format reports, using the existing history/downloads."""
import csv
import json
import os
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import fitz
from flask import Blueprint, current_app, jsonify, render_template, request, url_for
from werkzeug.utils import secure_filename

from webdata import db
from webdata.models import SummaryBandwith
from webdata.utils.bandwidth_v2 import CSV_FIELDS, FIELDS, csv_row, extract_from_pdf

summary_bandwith_2 = Blueprint('summary_bandwith_2', __name__)


@summary_bandwith_2.get('/')
def index():
    return render_template('summary_bandwith/new_format.html')


@summary_bandwith_2.post('/generate_csv')
def generate_csv():
    files = [file for file in request.files.getlist('pdf') if file.filename]
    if not files:
        return jsonify(error='No selected file', details='Select one or more new-format PDFs.'), 400
    if any(Path(file.filename).suffix.lower() != '.pdf' for file in files):
        return jsonify(error='Invalid file type', details='Only PDF files are supported. Unzip archives before uploading.'), 400

    def folder(key):
        path = Path(current_app.static_folder) / current_app.config[key]
        path.mkdir(parents=True, exist_ok=True)
        return path

    temp_folder = folder('TEMP_FOLDER')
    pdf_folder = folder('PDF_FOLDER_PATH')
    csv_folder = folder('CSV_FOLDER_PATH')
    generation_id = str(uuid.uuid4())
    pdf_path = pdf_folder / f'{generation_id}.pdf'
    csv_path = csv_folder / f'{generation_id}.csv'
    report_path = csv_folder / f'{generation_id}.json'
    published = []
    try:
        with TemporaryDirectory(dir=temp_folder) as temporary, fitz.open() as combined:
            names, records = [], []
            for index, file in enumerate(files):
                name = secure_filename(file.filename) or f'report_{index + 1}.pdf'
                path = Path(temporary) / f'{index}.pdf'
                file.save(path)
                # Validate every input before publishing any files/history record.
                try:
                    with fitz.open(path) as source:
                        if source.needs_pass or not len(source):
                            raise ValueError('Empty or password-protected PDF.')
                        combined.insert_pdf(source)
                except (RuntimeError, ValueError) as exc:
                    return jsonify(error='Invalid PDF', details=f'{name}: {exc}'), 400
                names.append(name)
                try:
                    rows = extract_from_pdf(path)
                except ValueError as exc:
                    rows = [{'PAGE': '', 'BRANCH_CODE': '', 'START_TIME': '', 'END_TIME': '',
                             **dict.fromkeys(FIELDS), 'STATUS': 'error', 'DETAILS': str(exc)}]
                records.extend(dict(row, SOURCE_FILE=name) for row in rows)

            counts = dict(Counter(row['STATUS'] for row in records))
            if not any(row['STATUS'] != 'error' for row in records):
                return jsonify(error='No readable new-format charts',
                               details='Check the reports below and try again.',
                               issues=records), 422
            report = {'file_count': len(files), 'row_count': len(records),
                      'counts': counts, 'timezone': 'WIB (UTC+07:00)', 'records': records}
            # Build outputs in temporary storage first; clean up on persistence failure.
            staged_pdf = Path(temporary) / 'combined.pdf'
            combined.save(staged_pdf)
            staged_csv = Path(temporary) / 'result.csv'
            with staged_csv.open('w', newline='', encoding='utf-8-sig') as output:
                writer = csv.DictWriter(output, fieldnames=CSV_FIELDS)
                writer.writeheader()
                writer.writerows(csv_row(row) for row in records)
            staged_report = Path(temporary) / 'report.json'
            staged_report.write_text(json.dumps(report, indent=2), encoding='utf-8')
            for staged, destination in ((staged_pdf, pdf_path), (staged_csv, csv_path), (staged_report, report_path)):
                os.replace(staged, destination)
                published.append(destination)
            generation = SummaryBandwith(
                id=generation_id,
                name=f"Summary Bandwith 2 - {datetime.now():%d:%m:%y %H:%M}",
                pdf_filename=pdf_path.name, pdf_original_name=', '.join(names),
                csv_filename=csv_path.name)
            db.session.add(generation)
            db.session.commit()
        return jsonify(id=generation_id, csv_filename=csv_path.name,
                       file_count=len(files), row_count=len(records), counts=counts,
                       detail_url=url_for('summary_bandwith.detail', id=generation_id),
                       csv_url=url_for('main.download_csv', id=generation_id))
    except Exception:
        db.session.rollback()
        for path in published:
            path.unlink(missing_ok=True)
        current_app.logger.exception('New-format report generation failed')
        return jsonify(error='CSV generation failed',
                       details='Check that Tesseract is installed and the configured output folders are writable. See the server log for details.'), 500
