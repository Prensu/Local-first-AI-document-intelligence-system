"""Single-writer local document library and literal, Unicode-aware page search."""
from contextlib import contextmanager
import fcntl
import hashlib
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unicodedata

from . import ocr

MAX_BYTES = 512 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL,
    created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    total INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL CHECK(state IN ('queued','running','ready','failed')),
    error TEXT, blank INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pages (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    number INTEGER NOT NULL CHECK(number > 0),
    text TEXT NOT NULL, normalized TEXT NOT NULL,
    PRIMARY KEY(document_id,number)
);
"""


class InvalidDocument(ValueError):
    pass


def normalize(value):
    # Keep vowel signs, virama and other combining marks. Ignore line wrapping.
    return " ".join(unicodedata.normalize("NFC", value).split()).casefold()


def display_name(value):
    name = value.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf")).strip()
    if not name.lower().endswith(".pdf"):
        raise InvalidDocument("Select a PDF file.")
    return name[:156] + ".pdf" if len(name) > 160 else name


class Library:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.db = self.root / "local.db"
        self.docs = self.root / "documents"
        self.work = self.root / "work"

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.db, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def writer(self):
        """Own this store for the CLI import or the full single-worker server lifetime."""
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.stat().st_mode & 0o077:
            raise RuntimeError("Choose a private data directory with mode 700.")
        with (self.root / ".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("This library is busy. Stop the other writer first.") from exc
            self.docs.mkdir(mode=0o700, exist_ok=True)
            self.work.mkdir(mode=0o700, exist_ok=True)
            for item in self.work.glob("folio-ocr-????????"):
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item)
            with self.connection() as db:
                db.executescript(SCHEMA)
                db.execute("""UPDATE documents SET state='failed',
                              error='OCR was interrupted.'
                              WHERE state IN ('running','queued')""")
            yield self

    def register(self, stream, filename):
        name = display_name(filename)
        digest = hashlib.sha256()
        size = 0
        with TemporaryDirectory(dir=self.work, prefix="folio-ocr-") as tmp:
            source = Path(tmp) / "original.pdf"
            with source.open("wb") as f:
                while chunk := stream.read(1024 * 1024):
                    if not size and not chunk.startswith(b"%PDF-"):
                        raise InvalidDocument("The file does not have a PDF header.")
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise InvalidDocument("PDF exceeds 512 MiB.")
                    digest.update(chunk)
                    f.write(chunk)
            if not size:
                raise InvalidDocument("The file is empty.")
            doc_id = digest.hexdigest()
            try:
                edges = ocr.inspect_pdf(source)
            except ocr.OCRError as exc:
                raise InvalidDocument(str(exc)) from exc
            folder = self.docs / doc_id
            with self.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                prior = db.execute("SELECT state FROM documents WHERE id=?", (doc_id,)).fetchone()
                if prior and prior["state"] in ("running", "queued"):
                    return doc_id, None
                if (prior and prior["state"] == "ready" and
                        (folder / "original.pdf").is_file() and (folder / "searchable.pdf").is_file()):
                    return doc_id, None
                folder.mkdir(mode=0o700, exist_ok=True)
                source.replace(folder / "original.pdf")
                db.execute("DELETE FROM documents WHERE id=?", (doc_id,))
                db.execute("""INSERT INTO documents(id,name,size,total,state)
                              VALUES(?,?,?,?,'queued')""", (doc_id, name, size, len(edges)))
            return doc_id, edges

    def process(self, doc_id, edges):
        """Publish all pages in one transaction, after the searchable PDF is complete."""
        folder = self.docs / doc_id
        source = folder / "original.pdf"
        output = folder / "searchable.pdf"
        stage = "Starting OCR"
        try:
            with self.connection() as db:
                db.execute("UPDATE documents SET state='running' WHERE id=?", (doc_id,))
            with TemporaryDirectory(dir=self.work, prefix="folio-ocr-") as tmp:
                work = Path(tmp)
                parts, rows = [], []
                for number, edge in enumerate(edges, 1):
                    stage = f"Page {number}"
                    pdf, text = ocr.recognize(source, number, edge, work)
                    parts.append(pdf)
                    rows.append((doc_id, number, text, normalize(text)))
                    with self.connection() as db:
                        db.execute("UPDATE documents SET done=? WHERE id=?", (number, doc_id))
                stage = "Joining pages"
                result = work / "searchable.pdf"
                ocr.assemble(parts, result)
                with self.connection() as db:
                    db.executemany("INSERT INTO pages VALUES(?,?,?,?)", rows)
                    result.replace(output)
                    db.execute("UPDATE documents SET state='ready', blank=? WHERE id=?",
                               (sum(not row[2] for row in rows), doc_id))
        except Exception as exc:
            # Persist failures without logging input data, OS paths or tool stderr.
            reason = str(exc) if isinstance(exc, ocr.OCRError) else (
                f"{type(exc).__name__}. Check free space and run doctor.")
            with self.connection() as db:
                db.execute("UPDATE documents SET state='failed',error=? WHERE id=?",
                           (f"{stage}: {reason}", doc_id))

    def documents(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM documents ORDER BY rowid DESC")]

    def get(self, doc_id):
        with self.connection() as db:
            row = db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
            return dict(row) if row else None

    def page(self, doc_id, number):
        with self.connection() as db:
            row = db.execute("SELECT text FROM pages WHERE document_id=? AND number=?",
                             (doc_id, number)).fetchone()
            return row["text"] if row else None

    def search(self, query, offset=0, limit=50):
        term = normalize(query)
        if not term or len(term) > 200:
            raise ValueError("Enter a search of 1 to 200 characters.")
        sql = """SELECT d.id, d.name, p.number, p.text, instr(p.normalized, ?) AS pos
                 FROM pages p JOIN documents d ON d.id=p.document_id
                 WHERE d.state='ready' AND instr(p.normalized, ?) > 0
                 ORDER BY d.rowid DESC, p.number LIMIT ? OFFSET ?"""
        with self.connection() as db:
            rows = db.execute(sql, (term, term, limit + 1, offset)).fetchall()
        hits = []
        for row in rows[:limit]:
            # Map case-folded positions back to original casing even for ß → ss.
            text = " ".join(unicodedata.normalize("NFC", row["text"]).split())
            pos = row["pos"] - 1
            if len(text) != len(normalize(text)):
                indices = [i for i, c in enumerate(text) for _ in c.casefold()]
                start = indices[pos]
                end = indices[pos + len(term) - 1] + 1
            else:
                start, end = pos, pos + len(term)
            hits.append(dict(id=row["id"], name=row["name"], page=row["number"],
                             before=("…" if start > 60 else "") + text[max(0, start-60):start],
                             match=text[start:end],
                             after=text[end:end+90] + ("…" if end+90 < len(text) else "")))
        return {"hits": hits, "more": len(rows) > limit}
