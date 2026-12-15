"""Loopback FastAPI interface. No remote assets, model calls or outbound requests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import ocr
from .library import InvalidDocument, Library, MAX_BYTES

BASE = Path(__file__).resolve().parents[1]
SAMPLE = BASE / "examples" / "cooperative-scan.pdf"


def create_app(root):
    lib = Library(root)
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr")

    @asynccontextmanager
    async def lifespan(_app):
        ocr.check_tools()
        with lib.writer(), pool:
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != f"http://{request.headers.get('host')}":
            return JSONResponse({"detail": "Use the local app."}, 403)
        if request.method == "POST":
            if request.headers.get("x-local-ocr") != "1":
                return JSONResponse({"detail": "Missing local app header."}, 403)
            if request.url.path == "/api/documents":
                length = request.headers.get("content-length", "")
                if "transfer-encoding" in request.headers or not length.isdecimal():
                    return JSONResponse({"detail": "Content-Length is required."}, 411)
                if len(length) > 12 or int(length) > MAX_BYTES + 65536:
                    return JSONResponse({"detail": "PDF exceeds 512 MiB."}, 413)
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "Content-Security-Policy": ("default-src 'self'; connect-src 'self'; "
                                        "object-src 'none'; frame-ancestors 'none'; base-uri 'none'"),
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin",
        })
        return response

    def lookup(doc_id, *, ready=False, page=None):
        doc = lib.get(doc_id)
        if doc is None:
            raise HTTPException(404, "Unknown document.")
        if ready and doc["state"] != "ready":
            raise HTTPException(409, "Document is not ready.")
        if page is not None and not 1 <= page <= doc["total"]:
            raise HTTPException(404, "Unknown page.")
        return doc

    def enqueue(stream, name):
        try:
            key, edges = lib.register(stream, name)
        except InvalidDocument as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(507, "Check available space in local storage.") from exc
        if edges:
            pool.submit(lib.process, key, edges)
        return {"id": key, "duplicate": edges is None}

    @app.get("/api/documents")
    def documents():
        return lib.documents()

    @app.post("/api/documents", status_code=202)
    def upload(file: UploadFile):
        return enqueue(file.file, file.filename or "scan.pdf")

    @app.post("/api/sample", status_code=202)
    def sample():
        if not SAMPLE.is_file():
            raise HTTPException(404, "Run python3 examples/make_scan.py to generate the sample.")
        with SAMPLE.open("rb") as f:
            return enqueue(f, SAMPLE.name)

    @app.get("/api/search")
    def search(q: str = Query(min_length=1, max_length=200), offset: int = Query(0, ge=0, le=10**9)):
        try:
            return lib.search(q, offset)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/documents/{doc_id}")
    def status(doc_id: str):
        return lookup(doc_id)

    @app.get("/api/documents/{doc_id}/pages/{page}")
    def page_text(doc_id: str, page: int):
        lookup(doc_id, ready=True, page=page)
        return {"page": page, "text": lib.page(doc_id, page)}

    @app.get("/api/documents/{doc_id}/pages/{page}/image")
    def image(doc_id: str, page: int):
        lookup(doc_id, ready=True, page=page)
        with TemporaryDirectory(dir=lib.work, prefix="folio-ocr-") as tmp:
            try:
                jpg = ocr.render(lib.docs / doc_id / "original.pdf", page,
                                 Path(tmp) / "preview", edge=1440)
                return Response(jpg.read_bytes(), media_type="image/jpeg")
            except (ocr.OCRError, OSError) as exc:
                raise HTTPException(500, "Cannot render page preview.") from exc

    @app.get("/api/documents/{doc_id}/pdf")
    def download(doc_id: str):
        doc = lookup(doc_id, ready=True)
        path = lib.docs / doc_id / "searchable.pdf"
        if not path.is_file():
            raise HTTPException(404, "Searchable file missing from storage.")
        name = quote(doc["name"][:-4] + "-searchable.pdf", safe="")
        return FileResponse(path, media_type="application/pdf", headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{name}"
        })

    app.mount("/", StaticFiles(directory=BASE / "frontend", html=True), name="frontend")
    return app
