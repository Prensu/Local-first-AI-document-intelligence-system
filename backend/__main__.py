"""Run from the project root using python3 -m backend."""
import argparse
import os
from pathlib import Path
import sqlite3
import sys

from . import ocr
from .library import Library


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description="Offline English and Nepali OCR")
    cli.add_argument("--data", type=Path, default=Path.home() / ".local/share/local-ocr",
                     help="Private library directory. Use the same location on each run.")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Verify local programs and language packs")
    serve = commands.add_parser("serve", help="Start the local web app")
    serve.add_argument("--port", default=8765, type=int)
    ingest = commands.add_parser("ingest", help="Process a scanned PDF synchronously")
    ingest.add_argument("pdf", type=Path)
    find = commands.add_parser("search", help="Find literal text on indexed pages")
    find.add_argument("query")
    args = cli.parse_args()
    lib = Library(args.data)
    if args.command == "search":
        if not lib.db.is_file():
            raise RuntimeError("Import a PDF into this library first.")
        offset = 0
        while True:
            result = lib.search(args.query, offset)
            for hit in result["hits"]:
                print(f"{hit['name']} [{hit['id'][:10]}] · p. {hit['page']}  "
                      f"{hit['before']}{hit['match']}{hit['after']}")
            offset += len(result["hits"])
            if not result["more"]:
                break
        print(f"{offset} matching page(s)")
        return
    if args.command == "doctor":
        ocr.check_tools()
        import fastapi
        import uvicorn
        from python_multipart.multipart import parse_options_header  # noqa: F401
        print("OK", ocr.run(["tesseract", "--version"]).decode().splitlines()[0], ocr.LANGS)
        print(f"OK Poppler tools · SQLite {sqlite3.sqlite_version} · FastAPI {fastapi.__version__}"
              f" · Uvicorn {uvicorn.__version__} · multipart")
        print(f"Local data: {lib.root}")
    elif args.command == "serve":
        import uvicorn
        from .main import create_app
        print(f"Open http://127.0.0.1:{args.port} · Data: {lib.root}", flush=True)
        uvicorn.run(create_app(lib.root), host="127.0.0.1", port=args.port, access_log=False,
                    proxy_headers=False)
    elif args.command == "ingest":
        ocr.check_tools()
        with lib.writer(), args.pdf.open("rb") as stream:
            doc_id, edges = lib.register(stream, args.pdf.name)
            if edges:
                print(f"Running {ocr.LANGS} OCR on {len(edges)} page(s)…", flush=True)
                lib.process(doc_id, edges)
            doc = lib.get(doc_id)
            if doc["state"] != "ready":
                raise RuntimeError(doc["error"])
            print(f"{doc['total']} pages, {doc['blank']} without recognized text")
            print(lib.docs / doc_id / "searchable.pdf")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, ImportError, sqlite3.Error, ocr.OCRError) as exc:
        sys.exit(f"Error: {exc}")
