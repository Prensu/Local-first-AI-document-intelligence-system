"""Render an image-only bilingual cooperative record using local fonts."""
from pathlib import Path
from subprocess import check_output

from PIL import Image, ImageDraw, ImageFont, features
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

OUTPUT = Path(__file__).with_name("cooperative-scan.pdf")
INK, TEAL, STONE = "#192f38", "#086457", "#405964"


def font(nepali, size, bold=False):
    family = "Noto Sans Devanagari" if nepali else "Noto Sans"
    name = family + (":style=Bold" if bold else ":style=Regular")
    path = check_output(["fc-match", "-f", "%{file}", name], text=True)
    f = ImageFont.truetype(path, size)
    if f.getname()[0] != family:
        raise RuntimeError("Install fonts-noto-core and refresh fontconfig.")
    return f


def generate(path=OUTPUT):
    if not features.check("raqm"):
        raise RuntimeError("Install Pillow with RAQM for Devanagari shaping.")
    pages = [
        ("Savings ledger", "Quarterly deposit summary", [
            "Branch office     Lalitpur",
            "Account group     Mountain",
            "Member code     2048",
            "Deposit amount     NPR 12,500",
        ], "The deposit was recorded in the savings ledger."),
        ("सहकारी संस्था", "सदस्य विवरण", [
            "कार्यालय     ललितपुर",
            "ठेगाना     काठमाडौं नेपाल",
            "सदस्य समूह     हिमाल",
            "बचत रकम     पाँच हजार रुपैयाँ",
        ], "यो नमुना कागजात हो ।"),
        ("Field report", "Community library", [
            "Project location     Pokhara",
            "सार्वजनिक पुस्तकालय",
            "शिक्षा र विकास",
            "Books received     125",
        ], "The library received a new collection of books."),
    ]
    pdf = Canvas(str(path), pagesize=A4, invariant=1)
    pdf.setTitle("Synthetic cooperative records")
    for number, (title, sub, rows, note) in enumerate(pages, 1):
        im = Image.new("RGB", (1800, 2546), "#ffffff")
        draw = ImageDraw.Draw(im)

        def line(y, label, size, color=INK, bold=False, x=155):
            ne = any("\u0900" <= c <= "\u097f" for c in label)
            draw.text((x, y), label, font=font(ne, size, bold), fill=color, anchor="ls")

        line(212, "SAMPLE COOPERATIVE", 49, TEAL, True, 155)
        line(212, f"0{number} / 03", 44, STONE, x=1485)
        draw.line((155, 300, 1645, 300), TEAL, 5)
        line(565, title, 103, bold=True)
        line(730, sub, 69, TEAL)
        for i, label in enumerate(rows):
            y = 1025 + 207 * i
            line(y, label, 62)
            draw.line((155, y + 70, 1645, y + 70), "#b3c6c4", 2)
        line(1980, note, 53, STONE)
        draw.line((155, 2240, 1645, 2240), TEAL, 4)
        line(2350, "Synthetic record for offline OCR testing", 45, STONE)
        pdf.drawImage(ImageReader(im), 0, 0, *A4)
        pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    generate()
    print(OUTPUT)
