"""End-to-end tests for Rekap SPK Bulanan parser, app_settings, Word & PDF generation."""
import glob
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import fitz
from docx import Document

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEBAPP_DIR = PROJECT_ROOT / "webapp"
if str(WEBAPP_DIR) not in sys.path:
    sys.path.insert(0, str(WEBAPP_DIR))

from webdata import create_app, db  # noqa: E402
from webdata.utils.spk_rekap_parser import group_spk_items, parse_multiple_memos  # noqa: E402


class TestSpkRekap(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.tmp_dir.name, "test.db")
        self.app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
        })
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmp_dir.cleanup()

    def test_parse_all_sample_excels_matches_official_counts(self):
        paths = sorted(glob.glob(str(PROJECT_ROOT / "sampledata" / "*.xlsx")))
        self.assertEqual(len(paths), 8, "Expected 8 sample memo Excel files")
        entries = [(p, os.path.basename(p)) for p in paths]
        parsed = parse_multiple_memos(entries)
        self.assertEqual(parsed["report_period"], "Oktober 2026")
        groups = group_spk_items(parsed["items"])
        counts = {(g["category"], g["vendor"]): g["count"] for g in groups}
        expected = {
            ("Instalasi", "Telkomsel"): 47,
            ("Instalasi", "Indosat"): 37,
            ("Relokasi", "Telkomsel"): 5,
            ("Relokasi", "Indosat"): 1,
            ("Dismantle", "Telkomsel"): 18,
            ("Dismantle", "Indosat"): 1,
        }
        self.assertEqual(counts, expected)

    def test_flask_flow_upload_settings_and_downloads(self):
        # 1. Landing page & Settings page render
        r_home = self.client.get("/")
        self.assertEqual(r_home.status_code, 200)
        self.assertIn(b"Rekap SPK Bulanan", r_home.data)

        r_set = self.client.get("/spk_rekap/settings")
        self.assertEqual(r_set.status_code, 200)
        self.assertIn(b"ALEXANDER ARYO NUGROHO", r_set.data)

        # 2. Update settings in SQLite app_settings
        r_post_set = self.client.post(
            "/spk_rekap/settings",
            data={
                "spk_signer_name": "BUDI SANTOSO",
                "spk_signer_title": "Kabiro NIS B",
                "spk_created_by": "By : ABC",
                "spk_city": "Surabaya",
                "spk_letter_prefix": "/IIO/",
            },
            follow_redirects=True,
        )
        self.assertEqual(r_post_set.status_code, 200)
        self.assertIn(b"BUDI SANTOSO", r_post_set.data)

        # 3. Upload all 8 sample Excel files
        paths = sorted(glob.glob(str(PROJECT_ROOT / "sampledata" / "*.xlsx")))
        file_tuples = []
        for p in paths:
            with open(p, "rb") as f:
                file_tuples.append((io.BytesIO(f.read()), os.path.basename(p)))

        r_up = self.client.post(
            "/spk_rekap/upload",
            data={
                "excel_files": file_tuples,
                "letter_month": "November",
                "letter_year": "2026",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(r_up.status_code, 200)
        payload = r_up.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["total_items"], 109)
        self.assertEqual(payload["group_count"], 6)
        batch_id = payload["id"]

        # 4. Detail page & History page render
        r_det = self.client.get(f"/spk_rekap/detail/{batch_id}")
        self.assertEqual(r_det.status_code, 200)
        self.assertIn(b"Word (.docx)", r_det.data)
        self.assertIn(b"PDF (.pdf)", r_det.data)

        r_hist = self.client.get("/history")
        self.assertEqual(r_hist.status_code, 200)
        self.assertIn(b"Rekap SPK Bulanan History", r_hist.data)

        r_api = self.client.get("/spk_rekap/api/batches")
        self.assertEqual(r_api.status_code, 200)
        api_data = r_api.get_json()
        self.assertEqual(api_data["total"], 1)
        self.assertEqual(len(api_data["items"][0]["groups"]), 6)

        # 5. Download single Word (.docx) and verify custom settings are applied
        r_docx = self.client.get(f"/spk_rekap/download/{batch_id}/docx?category=Instalasi&vendor=Indosat")
        self.assertEqual(r_docx.status_code, 200)
        doc = Document(io.BytesIO(r_docx.data))
        full_docx_text = "\n".join(p.text for p in doc.paragraphs)
        for t in doc.tables:
            for row in t.rows:
                full_docx_text += "\n" + " | ".join(c.text for c in row.cells)
        self.assertIn("BUDI SANTOSO", full_docx_text)
        self.assertIn("Kabiro NIS B", full_docx_text)
        self.assertIn("By : ABC", full_docx_text)
        self.assertIn("Surabaya,     November 2026", full_docx_text)
        self.assertIn("LAMPIRAN", full_docx_text)

        # 6. Download single PDF (.pdf) and verify custom settings are applied
        r_pdf = self.client.get(f"/spk_rekap/download/{batch_id}/pdf?category=Relokasi&vendor=Indosat")
        self.assertEqual(r_pdf.status_code, 200)
        pdf_doc = fitz.open(stream=r_pdf.data, filetype="pdf")
        self.assertEqual(len(pdf_doc), 1, "Single-item Relokasi SPK should be 1 page")
        pdf_text = pdf_doc[0].get_text("text")
        self.assertIn("BUDI SANTOSO", pdf_text)
        self.assertIn("Surabaya", pdf_text)
        self.assertIn("PFM Kemakmuran Depok", pdf_text)
        self.assertIn("PFM Citayam Depok", pdf_text)
        pdf_doc.close()

        # 7. Download all as ZIP (both Word & PDF)
        for fmt in ("docx", "pdf"):
            r_zip = self.client.get(f"/spk_rekap/download/{batch_id}/{fmt}")
            self.assertEqual(r_zip.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(r_zip.data)) as zf:
                names = zf.namelist()
                self.assertEqual(len(names), 6)
                for n in names:
                    self.assertTrue(n.endswith(f".{fmt}"))


if __name__ == "__main__":
    unittest.main()
