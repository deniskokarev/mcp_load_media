"""MIME detection and category classification for mcp_browser.

Uses Python stdlib mimetypes only — no subprocess.
"""
import mimetypes
from pathlib import Path

# Ensure the mimetypes database is initialised (no-op if already done).
mimetypes.init()

# Extra mappings the stdlib may miss on some Linux systems.
_EXTRA: dict[str, str] = {
    ".webp": "image/webp",
    ".md":   "text/markdown",
    ".yaml": "application/yaml",
    ".yml":  "application/yaml",
    ".toml": "application/toml",
    ".jsonl": "application/jsonl",
}

for _ext, _mime in _EXTRA.items():
    if not mimetypes.guess_type(f"x{_ext}")[0]:
        mimetypes.add_type(_mime, _ext)


def detect_mime(path: str | Path) -> str | None:
    """Return MIME type for *path* based on file extension.

    Returns ``None`` if the extension is unrecognised.
    """
    mime, _ = mimetypes.guess_type(str(path))
    return mime


# MIME patterns that map to each user-visible category.
_TEXT_PREFIXES = ("text/",)
_TEXT_EXACT = frozenset({
    "application/json",
    "application/xml",
    "application/yaml",
    "application/toml",
    "application/jsonl",
    "application/pdf",
    "application/msword",
})
_TEXT_VNDPREFIX = "application/vnd.openxmlformats-officedocument."


def mime_category(mime: str | None) -> str:
    """Return ``'text'``, ``'image'``, or ``'unsupported'`` for a MIME type.

    ``None`` (unrecognised extension) → ``'unsupported'``.
    """
    if mime is None:
        return "unsupported"
    if mime.startswith("image/"):
        return "image"
    if any(mime.startswith(p) for p in _TEXT_PREFIXES):
        return "text"
    if mime in _TEXT_EXACT:
        return "text"
    if mime.startswith(_TEXT_VNDPREFIX):
        return "text"
    return "unsupported"
