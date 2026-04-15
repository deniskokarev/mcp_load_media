#!/usr/bin/env python3
"""
Generate binary test fixtures for mcp_browser e2e tests.

Run manually:
    .venv/bin/python test_content/generate.py

Or called automatically by test_script/test_mcp.py on first run.
Generated files are gitignored; only this script and identity.txt are committed.

Files produced:
  peter_second.jpg   600×400 JPEG  — "Peter The Second"  (under MAX_IMAGE_SIDE)
  peter_third.jpg   2000×1400 JPEG — "Peter The Third"   (over MAX_IMAGE_SIDE → resized on read)
  peter_fourth.pdf  single-page PDF — "Peter The Fourth" (text extraction)
  garbage.mp4       4 KB random bytes — excluded (video/mp4)
  garbage.zip       2 KB random bytes — excluded (application/zip)
"""
import random
import sys
from pathlib import Path

CONTENT_DIR = Path(__file__).parent
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _get_font(size: int):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(FONT_PATH, size=size)
    except OSError:
        return ImageFont.load_default(size=size)


def _draw_centered(draw, text: str, img_w: int, img_h: int, font, color=(20, 20, 20)):
    from PIL import ImageDraw  # noqa — already imported via draw
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((img_w - tw) / 2, (img_h - th) / 2), text, fill=color, font=font)


def make_medium_jpeg():
    """600×400, grey background, 'Peter The Second', font ~52px."""
    from PIL import Image, ImageDraw
    w, h = 600, 400
    img = Image.new("RGB", (w, h), color=(218, 218, 218))
    draw = ImageDraw.Draw(img)
    _draw_centered(draw, "Peter The Second", w, h, _get_font(52))
    p = CONTENT_DIR / "peter_second.jpg"
    img.save(p, "JPEG", quality=92)
    print(f"  {p.name}  {w}×{h}")


def make_large_jpeg():
    """2000×1400, light grey, 'Peter The Third', font ~90px — large canvas, moderate text."""
    from PIL import Image, ImageDraw
    w, h = 2000, 1400
    img = Image.new("RGB", (w, h), color=(235, 235, 235))
    draw = ImageDraw.Draw(img)
    _draw_centered(draw, "Peter The Third", w, h, _get_font(90))
    p = CONTENT_DIR / "peter_third.jpg"
    img.save(p, "JPEG", quality=88)
    print(f"  {p.name}  {w}×{h}")


def make_pdf():
    """Single-page PDF, centred 'Peter The Fourth', font 36pt."""
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=36)
    pdf.set_y(pdf.h / 2 - 10)
    pdf.cell(0, 20, "My name is Peter The Fourth.", align="C")
    p = CONTENT_DIR / "peter_fourth.pdf"
    pdf.output(str(p))
    print(f"  {p.name}")


def make_garbage():
    """Binary blobs with unsupported extensions → excluded by browser_find."""
    rng = random.Random(42)
    for name, size in [("garbage.mp4", 4096), ("garbage.zip", 2048)]:
        p = CONTENT_DIR / name
        p.write_bytes(bytes(rng.randint(0, 255) for _ in range(size)))
        print(f"  {p.name}  ({size} B random bytes)")


def generate_all(force: bool = False):
    targets = [
        "peter_second.jpg",
        "peter_third.jpg",
        "peter_fourth.pdf",
        "garbage.mp4",
        "garbage.zip",
    ]
    missing = [t for t in targets if not (CONTENT_DIR / t).exists()]
    if not missing and not force:
        return  # nothing to do

    print("Generating test_content/ fixtures...")
    make_medium_jpeg()
    make_large_jpeg()
    make_pdf()
    make_garbage()
    print("Done.")


if __name__ == "__main__":
    force = "--force" in sys.argv
    generate_all(force=force)
