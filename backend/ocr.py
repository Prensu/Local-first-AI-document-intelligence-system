"""Offline subprocess boundary. Only fixed commands and private paths reach the tools."""
import os
from pathlib import Path
import re
import shutil
import subprocess

LANGS = "eng+nep"
MAX_PAGES = 500
LONG_EDGE = 3200


class OCRError(Exception):
    """Safe to show without exposing raw tool diagnostics or private paths."""


def run(args, *, timeout=120):
    env = {**os.environ, "LC_ALL": "C", "OMP_THREAD_LIMIT": "2"}
    try:
        return subprocess.run(args, shell=False, check=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env).stdout
    except subprocess.TimeoutExpired as exc:
        raise OCRError(f"{args[0]} timed out after {timeout} seconds.") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise OCRError(f"{args[0]} could not process this file.") from exc


def check_tools():
    missing = [name for name in ("pdfinfo", "pdftoppm", "pdfunite", "pdftotext", "tesseract")
               if not shutil.which(name)]
    if missing:
        raise OCRError("Missing programs: " + ", ".join(missing) + ". See PHASE1.md.")
    installed = run(["tesseract", "--list-langs"], timeout=15).decode().splitlines()
    missing = sorted(set(LANGS.split("+")) - set(installed))
    if missing:
        raise OCRError("Missing Tesseract languages: " + ", ".join(missing)
                       + ". Install tesseract-ocr-eng and tesseract-ocr-nep.")


def inspect_pdf(path: Path):
    """Return the long edge in points of each page, in page order."""
    try:
        info = run(["pdfinfo", "-f", "1", "-l", str(MAX_PAGES), path],
                   timeout=30).decode("utf-8", errors="replace")
    except OCRError as exc:
        raise OCRError("Cannot read PDF. Check for damage or a password.") from exc
    if re.search(r"^Encrypted:\s+yes", info, re.M):
        raise OCRError("Encrypted PDFs are unsupported. Use an unlocked copy.")
    match = re.search(r"^Pages:\s+(\d+)", info, re.M)
    if not match or not 1 <= int(match[1]) <= MAX_PAGES:
        raise OCRError(f"Use a PDF with 1 to {MAX_PAGES} pages.")
    sizes = re.findall(r"^Page\s+\d+ size:\s+([\d.]+) x ([\d.]+) pts", info, re.M)
    edges = [max(float(w), float(h)) for w, h in sizes]
    if len(edges) != int(match[1]) or any(n < 100 or n > 3000 for n in edges):
        raise OCRError("Unsupported or missing page dimensions.")
    return edges


def render(source, page, prefix, edge=LONG_EDGE):
    run(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
         "-scale-to", str(edge), "-jpeg", "-jpegopt", "quality=94", source, prefix])
    return prefix.with_suffix(".jpg")


def recognize(source, number, points, work):
    """Use the same engine pass for the PDF text layer and the SQLite transcript."""
    image = render(source, number, work / "raster")
    prefix = work / f"sheet-{number:04d}"
    # Pass the effective resolution so the searchable copy retains the paper size.
    dpi = min(2400, round(72 * LONG_EDGE / points))
    run(["tesseract", image, prefix, "-l", LANGS, "--dpi", str(dpi), "pdf", "txt"],
        timeout=240)
    image.unlink()
    text = prefix.with_suffix(".txt").read_text(encoding="utf-8").strip()
    return prefix.with_suffix(".pdf"), text


def assemble(parts, destination):
    if len(parts) == 1:
        parts[0].replace(destination)
    else:
        run(["pdfunite", *parts, destination], timeout=300)
    if len(inspect_pdf(destination)) != len(parts):
        raise OCRError("Output page count does not match the input.")
