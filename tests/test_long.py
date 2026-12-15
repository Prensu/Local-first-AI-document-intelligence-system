"""Opt-in full OCR run on 116 synthetic pages, with no network dependencies."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest

from backend import ocr
from backend.library import Library

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "cooperative-scan.pdf"


@unittest.skipUnless(os.getenv("LONG_OCR") == "1", "set LONG_OCR=1 for 116 pages")
class LongScan(unittest.TestCase):
    def test_116_pages(self):
        ocr.check_tools()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["pdfseparate", SAMPLE, root / "sample-%d.pdf"], check=True)
            parts = [root / f"sample-{n % 3 + 1}.pdf" for n in range(116)]
            scan = root / "long.pdf"
            subprocess.run(["pdfunite", *parts, scan], check=True)
            start = time.monotonic()
            with Library(root / "storage").writer() as lib, scan.open("rb") as f:
                key, edges = lib.register(f, scan.name)
                self.assertEqual(len(edges), 116)
                lib.process(key, edges)
                doc = lib.get(key)
                self.assertEqual(doc["state"], "ready", doc["error"])
                self.assertEqual(doc["done"], 116)
                self.assertEqual(doc["blank"], 0)
                out = lib.docs / key / "searchable.pdf"
                self.assertEqual(len(ocr.inspect_pdf(out)), 116)
                for label, first in (("ledger", 1), ("सहकारी", 2), ("पुस्तकालय", 3)):
                    pages = [hit["page"] for hit in lib.search(label)["hits"]]
                    self.assertEqual(pages, list(range(first, 117, 3)))
                tail = subprocess.check_output(["pdftotext", "-f", "116", "-l", "116", out, "-"])
                self.assertIn("सहकारी", tail.decode())
                self.assertFalse(list(lib.work.iterdir()))
                print(f"116 pages in {time.monotonic()-start:.1f}s, {out.stat().st_size} output bytes")
