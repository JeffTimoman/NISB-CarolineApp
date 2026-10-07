import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webapp'))
from webdata import create_app, db
from webdata.models import SummaryBandwith
from webdata.utils.bandwidth_v2 import convert_to_kbps, parse_bandwidth_stats, parse_datetime_range
from convert import convert_json


class ParserTests(unittest.TestCase):
    def test_utc_and_wib_represent_same_workday(self):
        expected = ('2026-08-11 08:00:00', '2026-08-11 17:00:00')
        for zone, start, end in [('UTC', '01', '10'), ('WIB', '08', '17')]:
            text = f'Datetime range: Tue Aug 11 {start}:00:00 {zone} 2026 to Tue Aug 11 {end}:00:00 {zone} 2026'
            self.assertEqual(parse_datetime_range(text), expected)

    def test_timezone_conversion_rolls_date_forward(self):
        self.assertEqual(parse_datetime_range('Datetime range: Thu Dec 31 23:00:00 UTC 2026 to Fri Jan 1 01:00:00 UTC 2027'),
                         ('2027-01-01 06:00:00', '2027-01-01 08:00:00'))

    def test_invalid_date_is_not_returned_as_raw_text(self):
        for text in ('', 'Datetime range: bad to bad',
                     'Datetime range: Tue Aug 11 10:00:00 UTC 2026 to Tue Aug 11 01:00:00 UTC 2026'):
            with self.assertRaises(ValueError):
                parse_datetime_range(text)

    def test_missing_decimal_or_invalid_range_triggers_retry(self):
        for text in ('34.67 b/s 4.45 Mb/s 12148 kb/s 559.44 kb/s',
                     '34.67 b/s 4.45 Mb/s 9000.00 kb/s 559.44 kb/s',
                     '34.67 b/s 4.45 Mb/s 121.48 kb/s'):
            self.assertIsNone(parse_bandwidth_stats(text))

    def test_units_and_small_values_are_preserved(self):
        for value, expected in [('34.67 b/s', .03467), ('918.72 kb/s', 918.72),
                                ('26.27 Mb/s', 26270), ('1.50 Gb/s', 1500000), ('0 b/s', 0), (None, None)]:
            self.assertEqual(convert_to_kbps(value), expected)
        row = {'MIN': None, 'MAX': '26.27 Mb/s', 'STATUS': 'no_data'}
        self.assertEqual(convert_json([row])[0]['MIN'], None)
        self.assertEqual(row['MAX'], '26.27 Mb/s')

    def test_config_loads_root_env_from_other_directory(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'webapp'))
        for key in ('DEBUG', 'PORT', 'APP_USER'):
            env.pop(key, None)
        env['USER'] = 'mac-login-must-not-be-the-greeting'
        code = 'from webdata.config import Config; import json; print(json.dumps([Config.PORT,Config.DEBUG,Config.USER]))'
        with tempfile.TemporaryDirectory() as cwd:
            output = subprocess.check_output([sys.executable, '-c', code], cwd=cwd, env=env, text=True)
        self.assertEqual(json.loads(output), [9090, False, 'Olineee'])
        env.update(PORT='9191', DEBUG='yes', APP_USER='Test User')
        output = subprocess.check_output([sys.executable, '-c', code], cwd=ROOT, env=env, text=True)
        self.assertEqual(json.loads(output), [9191, True, 'Test User'])


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://',
                               'PDF_FOLDER_PATH': str(self.root / 'pdf'),
                               'CSV_FOLDER_PATH': str(self.root / 'csv'),
                               'TEMP_FOLDER': str(self.root / 'temp')})
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()
        self.temp.cleanup()

    def sample(self, archive, suffix):
        path = ROOT / 'webapp' / f'{archive}.zip'
        if not path.exists():
            self.skipTest(f'Local report archive unavailable: {path.name}')
        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if n.endswith(suffix))
            return z.read(name), Path(name).name

    def upload(self, samples):
        return self.client.post('/summary_bandwith_2/generate_csv',
            data={'pdf': [(io.BytesIO(content), name) for content, name in samples]},
            content_type='multipart/form-data')

    def test_home_menu_and_legacy_form(self):
        home = self.client.get('/')
        self.assertEqual(home.status_code, 200)
        self.assertIn(b'id="summaryBandwithFile"', home.data)
        self.assertIn(b'id="newFormatFiles"', home.data)
        self.assertEqual(self.client.get('/summary_bandwith_2/').status_code, 200)

    def test_missing_and_wrong_file_type(self):
        self.assertEqual(self.upload([]).status_code, 400)
        self.assertEqual(self.upload([(b'not a PDF', 'reports.zip')]).status_code, 400)
        self.assertEqual(self.upload([(b'not a PDF', 'bad.pdf')]).status_code, 400)
        self.assertEqual(SummaryBandwith.query.count(), 0)

    def test_real_reports_upload_download_and_history(self):
        samples = [self.sample('hilang', 'Cabang ISM & VTR 11-8-2026.pdf'),
                   self.sample('hilang', 'Cabang RJB & BDB 11-8-2026.pdf'),
                   self.sample('September', 'Cabang LAW & KUT 30-9-2026.pdf')]
        response = self.upload(samples)
        self.assertEqual(response.status_code, 200, response.json)
        result = response.json
        self.assertEqual(result['counts'], {'ok': 5, 'no_data': 1})
        download = self.client.get(result['csv_url'])
        self.assertEqual(download.status_code, 200)
        rows = {row['BRANCH_CODE']: row for row in csv.DictReader(io.StringIO(download.data.decode('utf-8-sig')))}
        self.assertEqual(len(rows), 6)
        # Chart order is VTR then ISM; the PDF title lists ISM then VTR.
        self.assertEqual(rows['ISM']['MAX (kbps)'], '4450.0')
        self.assertEqual(rows['VTR']['MAX (kbps)'], '12410.0')
        self.assertEqual(rows['ISM']['MIN (kbps)'], '0.03467')
        self.assertEqual(rows['ISM']['START_TIME'], '2026-08-11 08:00:00')
        self.assertEqual(rows['LAW']['MAX (kbps)'], '17100.0')
        self.assertEqual(rows['RJB']['STATUS'], 'no_data')
        self.assertEqual(rows['RJB']['MIN (kbps)'], '')
        detail = self.client.get(result['detail_url'])
        self.assertEqual(detail.status_code, 200)
        self.assertIn(b'Extraction results', detail.data)
        pdf = self.client.get(f"/download/pdf/{result['id']}")
        self.assertEqual(pdf.status_code, 200)
        self.assertLess(len(pdf.headers['Content-Disposition']), 150)
        import fitz
        with fitz.open(stream=pdf.data, filetype='pdf') as doc:
            self.assertEqual(len(doc), 3)
        self.assertEqual(self.client.get('/api/summary_bandwiths').json['total'], 1)
        self.assertEqual(list((self.root / 'temp').iterdir()), [])

    def test_invalid_input_does_not_publish_partial_batch(self):
        sample = self.sample('hilang', 'Cabang ISM & VTR 11-8-2026.pdf')
        self.assertEqual(self.upload([sample, (b'invalid', 'broken.pdf')]).status_code, 400)
        self.assertEqual(SummaryBandwith.query.count(), 0)
        for folder in ('pdf', 'csv', 'temp'):
            self.assertEqual(list((self.root / folder).iterdir()), [])

    def test_unrecognized_format_is_reported_not_silent_success(self):
        sample = self.sample('hilang', 'Cabang ISM & VTR 11-8-2026.pdf')
        with patch('webdata.summary_bandwith_2.routes.extract_from_pdf', side_effect=ValueError('Missing header')):
            response = self.upload([sample])
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json['issues'][0]['DETAILS'], 'Missing header')
        self.assertEqual(SummaryBandwith.query.count(), 0)

    def test_storage_failure_rolls_back_outputs(self):
        sample = self.sample('hilang', 'Cabang ISM & VTR 11-8-2026.pdf')
        with patch.object(db.session, 'commit', side_effect=RuntimeError('test failure')):
            response = self.upload([sample])
        self.assertEqual(response.status_code, 500)
        self.assertEqual(SummaryBandwith.query.count(), 0)
        for folder in ('pdf', 'csv', 'temp'):
            self.assertEqual(list((self.root / folder).iterdir()), [])


if __name__ == '__main__':
    unittest.main()
