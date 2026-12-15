from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from reportlab.pdfgen.canvas import Canvas

from tests.server import BASE, SAMPLE


class CLI(unittest.TestCase):
    def test_blank_page_preserves_source_numbers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmd = [sys.executable, "-m", "backend", "--data", str(root / "store")]
            subprocess.check_output([*cmd, "doctor"], cwd=BASE)
            subprocess.run(["pdfseparate", SAMPLE, root / "p-%d.pdf"], check=True)
            blank = root / "empty.pdf"
            pdf = Canvas(str(blank))
            pdf.showPage()
            pdf.save()
            scan = root / "scanned.pdf"
            subprocess.run(["pdfunite", root / "p-1.pdf", blank, root / "p-2.pdf", scan], check=True)
            output = subprocess.check_output([*cmd, "ingest", scan], cwd=BASE, text=True)
            self.assertIn("3 pages, 1 without recognized text", output)
            pdf_path = Path(output.strip().splitlines()[-1])
            self.assertTrue(pdf_path.is_file())
            self.assertFalse(subprocess.check_output(
                ["pdftotext", "-f", "2", "-l", "2", pdf_path, "-"]).strip())
            result = subprocess.check_output([*cmd, "search", "सहकारी"], cwd=BASE, text=True)
            self.assertIn("p. 3", result)
            self.assertIn("1 matching page", result)
