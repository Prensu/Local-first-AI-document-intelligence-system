from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import ocr
from backend.library import InvalidDocument, Library, display_name, normalize
from tests.server import SAMPLE


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lib = Library(self.tmp.name)
        self.raw = SAMPLE.read_bytes()

    def register(self):
        return self.lib.register(BytesIO(self.raw), "sample.pdf")

    def test_normalization_and_filename(self):
        self.assertEqual(normalize("  FoO\n  सहकारी "), "foo सहकारी")
        self.assertNotEqual(normalize("कि"), normalize("की"))
        self.assertEqual(normalize("Café"), normalize("Cafe\u0301"))
        self.assertEqual(display_name("../../a\\b\t.pdf"), "b.pdf")

    def test_literal_search_and_paging(self):
        with self.lib.writer():
            key, _ = self.register()
            original = "Straße 60%_\n  सदस्य विवरण"
            with self.lib.connection() as db:
                db.executemany("INSERT INTO pages VALUES(?,?,?,?)",
                               [(key, n, original, normalize(original)) for n in (1, 2, 3)])
                db.execute("UPDATE documents SET state='ready' WHERE id=?", (key,))
            results = self.lib.search("STRASSE", limit=2)
            self.assertEqual([h["page"] for h in results["hits"]], [1, 2])
            self.assertTrue(results["more"])
            self.assertEqual(results["hits"][0]["match"], "Straße")
            self.assertEqual(self.lib.search("%_ सदस्य", offset=2)["hits"][0]["page"], 3)
            self.assertFalse(self.lib.search("x' OR 1=1 --")["hits"])
            self.assertFalse(self.lib.search("_%")["hits"])

    def test_limit_and_missing_language(self):
        with self.lib.writer(), patch("backend.library.MAX_BYTES", 64):
            with self.assertRaises(InvalidDocument):
                self.register()
            self.assertEqual(self.lib.documents(), [])
        with patch("backend.ocr.run", return_value=b"eng\nosd\n"):
            with self.assertRaisesRegex(ocr.OCRError, "nep"):
                ocr.check_tools()
        with patch("backend.ocr.run", return_value=b"Pages: 501\n"):
            with self.assertRaisesRegex(ocr.OCRError, "500"):
                ocr.inspect_pdf(SAMPLE)
        with patch("backend.ocr.run", return_value=b"Encrypted: yes\n"):
            with self.assertRaisesRegex(ocr.OCRError, "Encrypted"):
                ocr.inspect_pdf(SAMPLE)

    def test_failure_is_atomic_and_retryable(self):
        with self.lib.writer():
            key, edges = self.register()
            outcomes = [(Path("unused"), "partial text"), ocr.OCRError("job failed")]
            with patch("backend.ocr.recognize", side_effect=outcomes):
                self.lib.process(key, edges)
            self.assertEqual(self.lib.get(key)["state"], "failed")
            self.assertIn("Page 2", self.lib.get(key)["error"])
            self.assertIsNone(self.lib.page(key, 1))
            self.assertFalse((self.lib.docs / key / "searchable.pdf").exists())
            self.assertFalse(list(self.lib.work.iterdir()))
            self.assertEqual(self.register(), (key, edges))
            self.assertEqual(self.lib.get(key)["done"], 0)
            self.assertEqual(self.lib.get(key)["state"], "queued")

    def test_recovery_and_single_writer(self):
        with self.lib.writer():
            key, edges = self.register()
            with self.assertRaisesRegex(RuntimeError, "busy"):
                with Library(self.tmp.name).writer():
                    pass
            old = self.lib.work / "folio-ocr-12345678"
            old.mkdir()
        with self.lib.writer():
            self.assertFalse(old.exists())
            self.assertEqual(self.lib.get(key)["state"], "failed")
            self.assertEqual(self.register(), (key, edges))
            self.assertEqual(self.register(), (key, None))
