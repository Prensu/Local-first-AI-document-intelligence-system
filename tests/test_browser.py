"""Optional Playwright Chromium smoke test. External requests are blocked and recorded."""
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit

from tests.server import SAMPLE, local_server


@unittest.skipUnless(os.getenv("BROWSER_OCR") == "1", "set BROWSER_OCR=1 with Playwright + Chromium")
class BrowserTest(unittest.TestCase):
    def test_import_search_compare_download(self):
        from playwright.sync_api import sync_playwright

        with TemporaryDirectory() as tmp, local_server(tmp) as host:
            errors = []
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"), headless=True)
                page = browser.new_page(viewport={"width": 1280, "height": 880})
                page.set_default_timeout(45000)

                def intercept(route):
                    if urlsplit(route.request.url).netloc != host:
                        errors.append(route.request.url)
                        route.abort()
                    else:
                        route.continue_()

                page.route("**/*", intercept)
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.goto("http://" + host)
                page.locator("#choose").wait_for()
                page.locator("#picker").set_input_files(str(SAMPLE))
                page.locator(".row").wait_for()
                page.locator("#query").fill("सहकारी")
                page.get_by_text("Page 2", exact=True).click()
                page.wait_for_function("document.getElementById('transcript').textContent.includes('सहकारी')")
                page.wait_for_function("document.getElementById('scan').naturalWidth > 0")
                self.assertEqual(page.locator("#number").input_value(), "2")
                page.locator("#next").click()
                page.wait_for_function("document.getElementById('transcript').textContent.includes('library')")
                with page.expect_download() as event:
                    page.locator("#download").click()
                self.assertTrue(event.value.suggested_filename.endswith("-searchable.pdf"))
                self.assertIn("सहकारी", subprocess.check_output(["pdftotext", event.value.path(), "-"]).decode())
                page.set_viewport_size({"width": 390, "height": 840})
                self.assertTrue(page.evaluate("document.body.scrollWidth <= innerWidth"))
                page.locator("#back").click()
                page.locator("#clear").click()
                page.locator("#query").fill("ledger")
                page.get_by_text("Page 1", exact=True).wait_for()
                self.assertTrue(page.evaluate("document.body.scrollWidth <= innerWidth"))
                browser.close()
            self.assertEqual(errors, [])
