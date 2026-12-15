# Local-first document intelligence · Phase 1

Folio is the local interface for the [project roadmap](https://github.com/Prensu/Local-first-AI-document-intelligence-system/blob/main/readme.md). Import a scanned PDF, find a printed phrase in English or Nepali, check the source page and download a searchable PDF. The same library works from a terminal.

## Run on Ubuntu 26.04

Use the system Python from a terminal outside any virtual environment. Package installation needs an Ubuntu mirror or previously downloaded packages. Once installed, processing and search work without internet access. No account, model server, CUDA, npm or API key is required.

From the directory containing the download, run the following.

```bash
sudo apt update
sudo apt install unzip python3 python3-fastapi python3-uvicorn python3-python-multipart \
  tesseract-ocr tesseract-ocr-eng tesseract-ocr-nep poppler-utils \
  fonts-noto-core fontconfig python3-pil python3-reportlab
unzip offline-ocr.zip
cd offline-ocr
/usr/bin/python3 -m backend doctor
/usr/bin/python3 -m backend serve
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765) and select **Run sample**. The three-page scan in the ZIP contains only synthetic images. Keep the terminal open until OCR finishes. Use **Ctrl+C** to stop the server. To restart, run the last command from the same folder.

| Search for | Expected page | What to check |
| --- | ---: | --- |
| `ledger` | 1 | English deposit record |
| `सहकारी` | 2 | Nepali heading and vowel signs |
| `पुस्तकालय` or `Pokhara` | 3 | Both scripts on the same page |

Click the result to compare the original image with the transcript. Use the arrows or type a page number to navigate. **Searchable PDF** downloads the entire processed document. Check a word with Ctrl+F in your preferred PDF reader. Use **Import PDF** to add another scan. When starting with an empty library, choose **Choose PDF** or drop a PDF on the page.

The package name for the FastAPI upload parser on Ubuntu 26.04 is [python3-python-multipart](https://packages.ubuntu.com/resolute/python3-python-multipart). [Nepali language data](https://packages.ubuntu.com/resolute/tesseract-ocr-nep) and [FastAPI](https://packages.ubuntu.com/resolute/python3-fastapi) are in Ubuntu's Universe archive. If apt cannot locate these packages, check that Universe is active and update the package lists. If the language check fails, run `tesseract --list-langs` and ensure both `eng` and `nep` appear. An existing `TESSDATA_PREFIX` can override the system language directory.

## Terminal workflow

Stop the web server before a CLI import into the same library. Reads can run while the server is active. Use a separate private folder for a trial run.

```bash
DATA="$HOME/.local/share/ocr-trial"
/usr/bin/python3 -m backend --data "$DATA" ingest examples/cooperative-scan.pdf
/usr/bin/python3 -m backend --data "$DATA" search "Savings ledger"
/usr/bin/python3 -m backend --data "$DATA" search "सहकारी"
/usr/bin/python3 -m backend --data "$DATA" serve --port 8766
```

The import prints the output PDF path. Replace the sample path with a quoted path to a local scanned PDF. Search terms passed as shell arguments may appear in shell history. Use the web search field for private queries.

## Reproduce the checks

Run from the project root. The ZIP includes the scan. In a source-only checkout, generate it first. The generator uses Pillow with RAQM and locally installed Noto Sans and Noto Sans Devanagari fonts. It embeds only page images in the PDF. Font package versions can change the rendered pixels and OCR.

```bash
# Only needed for a source-only checkout or to regenerate the sample
/usr/bin/python3 examples/make_scan.py

# Eight tests using isolated temporary libraries
/usr/bin/python3 -m unittest -v tests.test_library tests.test_cli tests.test_http

# Longer test with 116 real OCR passes over repeated synthetic pages
LONG_OCR=1 /usr/bin/python3 -m unittest -v tests.test_long
```

The long test checks the exact list of pages for three terms, the total page count, the text on the last PDF page and work file cleanup. Repeating three pages tests the pipeline at that length. It cannot measure accuracy on 116 different historical scans.

An optional desktop and mobile-width Chromium check imports the synthetic PDF through the file picker, searches both languages, opens a preview and downloads the result. It blocks page requests outside its local test server. If desired, install Playwright and its browser once while online. The following uses a separate virtual environment so the application still uses Ubuntu's packages.

```bash
sudo apt install python3-venv
/usr/bin/python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
BROWSER_OCR=1 .venv/bin/python -m unittest -v tests.test_browser
```

Set `CHROMIUM` to the absolute path of an existing compatible binary to use it instead of the Playwright download. The browser check is optional. Standard tests use Python, Poppler and Tesseract.

## How the app works

1. FastAPI accepts a local PDF. The app validates the file header, size, encryption status and page count. SHA-256 identifies duplicate content even if a file has a new name. The app uses the hash for storage paths.
2. One worker renders one page at a time with Poppler. The longer edge is 3,200 pixels, approximately 274 dpi for A4. Tesseract runs with `eng+nep` and a two-thread OpenMP limit. The same pass produces a searchable page PDF and UTF-8 text. Poppler combines pages in order.
3. SQLite stores document state, page progress and one transcript per source page. Search becomes available only after the output page count is checked and the complete set of page rows commits. A failed or interrupted job can be retried from page 1 by importing the same PDF. Duplicates reuse completed output.
4. Search uses literal SQLite substring matching over NFC-normalized, case-folded text with collapsed whitespace. Devanagari vowel signs remain significant. Results show one hit per matching page, its page number and a short excerpt. Results are paginated in groups of 50. A scan over all stored text is suitable for a small library. There is no semantic search or spelling correction.

The CPU handles OCR. The RTX 3060 and its 6 GB VRAM remain available for other work. Ollama and Qwen are unnecessary for literal search and faithful transcripts. No LLM rewrites names, amounts or dates. Classification, field extraction, validation, sync and natural-language retrieval remain future phases. The small web app uses static HTML, CSS and JavaScript served by FastAPI to avoid a frontend toolchain or CDN.

## Storage and privacy

By default the library is under `~/.local/share/local-ocr/`, outside the source tree. Choose an unused private directory with `--data` before the command to move it to another local disk. An existing data directory must have mode 0700. Use a Linux filesystem that supports permissions and file locking.

| Local path within the library | Contents |
| --- | --- |
| `local.db` | SQLite documents, progress, page text and normalized text |
| `documents/<sha256>/original.pdf` | Exact input copy, including inputs retained for failed jobs |
| `documents/<sha256>/searchable.pdf` | Downloadable result after successful processing |
| `work/` | Processing files removed after each job and stale work cleaned at next startup |
| `.lock` | One CLI importer or server per library |

Uploads can also use OS temporary storage. Downloaded copies go to your browser's download folder. Allow disk space for the input, temporary pages and the final PDF. Stop the server before backing up the entire library. Use a separate trial directory if you intend to discard a test library later. No in-app deletion is included.

The server listens on 127.0.0.1 only. It limits accepted hosts, checks browser origins and requires a custom header for imports. Web assets are local, browser responses request no caching and Uvicorn access logging is disabled. The application has no outbound service integrations. Keep it on a trusted single-user machine. Other local processes may reach the API. There is no login, per-user isolation or application-level encryption. Use disk encryption, a private browser profile and a folder outside cloud synchronization. Disable browser cloud spellcheck and untrusted extensions. Do not expose the port to a LAN or public network. Process trusted PDFs with up-to-date OS packages.

## Constraints and verification

- Accepts unlocked scanned PDFs up to 512 MiB and 500 pages. The supported long page edge is 100 to 3,000 PDF points. A blank page retains its page number. The UI flags pages without text.
- The output is a rasterized, JPEG-compressed derivative with invisible text. Keep the original for archival use. File size, exact page dimensions, selectable text, forms, bookmarks, signatures, annotations and metadata can change or be lost in the derivative. Even digital originals are re-OCRed. The app does not deskew, auto-orient or read handwriting reliably.
- Compare important fields visually. In the sample run, OCR joined the currency and amount as `NPR12,500`. Literal searches for `12,500` still work. PDF viewer text grouping can differ from SQLite results.
- Verified in an isolated Debian 13 workspace with Python 3.12.16, Tesseract 5.5.0, Poppler 25.03/26.05, SQLite 3.55.0, FastAPI 0.141.1, Uvicorn 0.52.1 and python-multipart 0.0.32. The Nepali model came from [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast/blob/main/nep.traineddata), Git blob `948e365b55f9fe8179dde2ff0134feffb210496e`. The software archive contains no trained models.
- Verified with synthetic documents only. HTTP uploads, persisted page search after restart, PDF text extraction in both scripts, blank-page numbering, duplicate handling, retry state and the 116-page test passed. The interface logic was exercised with a simulated DOM against the real HTTP server. Chromium was unavailable for a rendered browser check. Confirm Ubuntu package compatibility, visual layout, performance, disk usage and accuracy on your own scans locally.

## API and source review

The browser uses `POST /api/documents` with a multipart field named `file` or `POST /api/sample`. Both require header `X-Local-OCR: 1`. The response contains an ID and a duplicate flag. Poll `GET /api/documents/{id}` until the state is `ready` or `failed`. Search with `GET /api/search?q=ledger&offset=0`. Under `/api/documents/{id}`, use `/pages/2` for the transcript, `/pages/2/image` for a source preview and `/pdf` for the searchable download.

The proposed source change adds `backend/`, `frontend/`, `examples/make_scan.py`, `tests/`, `.gitignore` and this guide. It leaves the existing project specification intact. The downloadable ZIP includes a generated scan for convenience. The Git patch excludes generated PDFs, the database, language data and private documents.
