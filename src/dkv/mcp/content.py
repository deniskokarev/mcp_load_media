"""Content readers for mcp_browser.

  read_text(path, max_bytes)  → str
  read_pdf(path, max_bytes)   → str
  read_image(path, max_side)  → Image  (FastMCP Image helper)
"""
import io
from pathlib import Path

from mcp.server.fastmcp import Image

# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------

def read_text(path: Path, max_bytes: int) -> str:
    """Read a text file, truncating at *max_bytes* of decoded output."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")

    if len(text.encode("utf-8")) <= max_bytes:
        return text

    # Truncate cleanly on a character boundary
    encoded = text.encode("utf-8")[:max_bytes]
    truncated = encoded.decode("utf-8", errors="ignore")
    return truncated + f"\n\n(truncated at {max_bytes // 1024} KB)"


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def read_pdf(path: Path, max_bytes: int) -> str:
    """Extract text from a PDF via pypdf, truncating at *max_bytes*."""
    import pypdf  # lazy import — not everyone has it installed

    reader = pypdf.PdfReader(str(path))
    parts: list[str] = []
    for page in reader.pages:
        parts.append(page.extract_text() or "")

    text = "\n".join(parts)
    file_size = path.stat().st_size

    if len(text.strip()) < 100 and file_size > 10_000:
        return (
            f"[Warning: appears to be a scanned PDF with no text layer — "
            f"{len(reader.pages)} page(s), {file_size // 1024} KB source file]"
        )

    if len(text.encode("utf-8")) <= max_bytes:
        return text

    encoded = text.encode("utf-8")[:max_bytes]
    truncated = encoded.decode("utf-8", errors="ignore")
    total_pages = len(reader.pages)
    return truncated + f"\n\n(truncated at {max_bytes // 1024} KB — {total_pages} page(s) total)"


# ---------------------------------------------------------------------------
# Image
# ---------------------------------------------------------------------------

def read_image(path: Path, max_side: int) -> Image:
    """Open an image, downsample if needed, return a FastMCP Image object."""
    from PIL import Image as PilImage  # lazy import

    img = PilImage.open(path)

    # Convert palette modes to RGB/RGBA for format compatibility
    if img.mode not in ("RGB", "RGBA", "L"):
        img = img.convert("RGB")

    w, h = img.size
    if max(w, h) > max_side:
        scale = max_side / max(w, h)
        new_w = max(1, int(w * scale))
        new_h = max(1, int(h * scale))
        img = img.resize((new_w, new_h), PilImage.Resampling.LANCZOS)

    # llama-server only accepts JPEG and PNG — convert everything else to JPEG.
    suffix = path.suffix.lower()
    if suffix in (".png",):
        fmt = "PNG"
    else:
        fmt = "JPEG"

    if fmt == "JPEG" and img.mode in ("RGBA", "P"):
        img = img.convert("RGB")

    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return Image(data=buf.getvalue(), format=fmt.lower())
