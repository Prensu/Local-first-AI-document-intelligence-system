import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from urllib.parse import urlencode

from tests.server import SAMPLE, local_server

POST_HEADERS = {"X-Local-OCR": "1"}


def request(host, path, method="GET", body=None, headers=None, expected=200):
    conn = HTTPConnection(host, timeout=40)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        if response.status != expected:
            raise AssertionError((response.status, data[:120]))
        if response.headers.get_content_type() == "application/json":
            return json.loads(data)
        return data
    finally:
        conn.close()


def upload(host, data, name="scan.pdf", expected=202):
    headers = {**POST_HEADERS, "Content-Type": "multipart/form-data; boundary=local-test"}
    body = (f'--local-test\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            'Content-Type: application/pdf\r\n\r\n').encode() + data + b'\r\n--local-test--\r\n'
    return request(host, "/api/documents", "POST", body, headers, expected)


def extract(pdf, page):
    return subprocess.check_output(["pdftotext", "-f", str(page), "-l", str(page), pdf, "-"]).decode()


class LocalHTTP(unittest.TestCase):
    def test_bilingual_round_trip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = SAMPLE.read_bytes()
            self.assertFalse(subprocess.check_output(["pdftotext", SAMPLE, "-"]).strip())
            with local_server(tmp) as host:
                self.assertIn(b"Document library", request(host, "/"))
                self.assertIn(b"/api/", request(host, "/app.js"))
                self.assertIn(b"color:", request(host, "/style.css"))
                data = upload(host, raw, "../सहकारी.pdf")
                key = hashlib.sha256(raw).hexdigest()
                self.assertEqual(data, {"id": key, "duplicate": False})
                url = "/api/documents/" + key
                self.assertTrue(request(host, "/api/sample", "POST", headers=POST_HEADERS,
                                        expected=202)["duplicate"])
                for _ in range(300):
                    status = request(host, url)
                    if status["state"] in ("ready", "failed"):
                        break
                    time.sleep(.25)
                self.assertEqual(status["state"], "ready", status)
                self.assertEqual(status["name"], "सहकारी.pdf")
                self.assertEqual((status["done"], status["total"], status["blank"]), (3, 3, 0))
                self.assertEqual(len(request(host, "/api/documents")), 1)
                self.assertEqual((root / "documents" / key / "original.pdf").read_bytes(), raw)
                result = root / "check.pdf"
                result.write_bytes(request(host, url + "/pdf"))
                for label, number in (("Savings ledger", 1), ("सहकारी", 2), ("पुस्तकालय", 3),
                                      ("Pokhara", 3)):
                    response = request(host, "/api/search?" + urlencode({"q": label.upper()}))
                    self.assertEqual([(r["id"], r["page"]) for r in response["hits"]], [(key, number)])
                    self.assertIn(label, request(host, f"{url}/pages/{number}")["text"])
                    self.assertIn(label, extract(result, number))
                self.assertTrue(request(host, url + "/pages/2/image").startswith(b"\xff\xd8"))
                request(host, url + "/pages/4", expected=404)
                request(host, "/api/documents/fake", expected=404)
                self.assertFalse(list((root / "work").iterdir()))
            with sqlite3.connect(root / "local.db") as db:
                self.assertEqual(db.execute("SELECT count(*) FROM pages").fetchone()[0], 3)
            with local_server(tmp) as host:
                data = request(host, "/api/search?q=ledger")
                self.assertEqual(data["hits"][0]["page"], 1)
                self.assertTrue(upload(host, raw)["duplicate"])

    def test_failed_uploads_and_boundaries(self):
        with TemporaryDirectory() as tmp, local_server(tmp) as host:
            request(host, "/api/sample", "POST", expected=403)
            request(host, "/api/sample", "POST", headers={**POST_HEADERS, "Origin": "https://other.invalid"},
                    expected=403)
            request(host, "/api/documents", headers={"Host": "other.invalid"}, expected=400)
            upload(host, b"", expected=400)
            upload(host, b"plain text", expected=400)
            upload(host, b"%PDF-1.7\ncorrupt", expected=400)
            upload(host, SAMPLE.read_bytes(), "scan.jpg", expected=400)
            request(host, "/api/search?q=%20", expected=400)
            self.assertEqual(request(host, "/api/documents"), [])
            self.assertFalse(list((Path(tmp) / "work").iterdir()))
