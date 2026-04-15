"""Filesystem helpers for mcp_browser.

Provides:
  safe_resolve  — path traversal guard
  FileInfo      — stat + MIME metadata for a single file
  find_files    — recursive search with filtering, split into loadable + excluded
"""
import fnmatch
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from .mime_detect import detect_mime, mime_category


@dataclass
class FileInfo:
    path: Path
    mime: str | None
    category: str       # 'text' | 'image' | 'unsupported'
    size: int           # bytes
    mtime: float        # Unix timestamp


def safe_resolve(path: str, base: Path) -> Path:
    """Resolve *path* relative to *base*, raising ValueError on traversal."""
    resolved = (base / path).resolve()
    if not resolved.is_relative_to(base.resolve()):
        raise ValueError(f"Path escapes base dir: {path!r}")
    return resolved


def _parse_duration(s: str) -> float:
    """Parse '2h', '3d', '1w' → seconds."""
    s = s.strip().lower()
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
    if s[-1] in units:
        return float(s[:-1]) * units[s[-1]]
    raise ValueError(f"Unknown duration format: {s!r}. Use e.g. '2h', '3d', '1w'.")


def _parse_size(s: str) -> int:
    """Parse '10k', '2m', '1g' → bytes."""
    s = s.strip().lower()
    units = {"k": 1024, "m": 1024**2, "g": 1024**3}
    if s[-1] in units:
        return int(float(s[:-1]) * units[s[-1]])
    return int(s)  # plain bytes


@dataclass
class FindResult:
    loadable: list[FileInfo] = field(default_factory=list)
    excluded: list[FileInfo] = field(default_factory=list)
    total_matched: int = 0   # files passing name/time/size filters (before type filter)


def find_files(
    directory: Path,
    *,
    types: str = "all",          # 'text' | 'image' | 'all'
    name: str = "*",
    newer_than: str | None = None,
    older_than: str | None = None,
    min_size: str | None = None,
    max_size: str | None = None,
    text_only: bool = False,
) -> FindResult:
    """Walk *directory* and return a :class:`FindResult`.

    Loadable: files whose MIME category is compatible with *types* (and
    *text_only* mode).  Excluded: everything else.  Both lists are sorted
    newest-first.
    """
    now = time.time()
    newer_secs = _parse_duration(newer_than) if newer_than else None
    older_secs = _parse_duration(older_than) if older_than else None
    min_bytes  = _parse_size(min_size)  if min_size  else None
    max_bytes  = _parse_size(max_size)  if max_size  else None

    loadable: list[FileInfo] = []
    excluded: list[FileInfo] = []

    for dirpath, _dirs, filenames in os.walk(directory, followlinks=False):
        # Skip hidden directories (e.g. .git)
        _dirs[:] = [d for d in _dirs if not d.startswith(".")]
        for fname in filenames:
            if fname.startswith("."):
                continue
            if not fnmatch.fnmatch(fname, name):
                continue

            fpath = Path(dirpath) / fname
            try:
                st = fpath.stat()
            except OSError:
                continue

            fsize = st.st_size
            fmtime = st.st_mtime

            # Time filters
            age = now - fmtime
            if newer_secs is not None and age > newer_secs:
                continue
            if older_secs is not None and age < older_secs:
                continue

            # Size filters
            if min_bytes is not None and fsize < min_bytes:
                continue
            if max_bytes is not None and fsize > max_bytes:
                continue

            mime = detect_mime(fpath)
            cat  = mime_category(mime)

            fi = FileInfo(path=fpath, mime=mime, category=cat, size=fsize, mtime=fmtime)

            # Determine loadable vs excluded
            if cat == "unsupported":
                excluded.append(fi)
            elif text_only and cat == "image":
                excluded.append(fi)
            elif types == "text" and cat != "text":
                excluded.append(fi)
            elif types == "image" and cat != "image":
                excluded.append(fi)
            else:
                loadable.append(fi)

    loadable.sort(key=lambda f: f.mtime, reverse=True)
    excluded.sort(key=lambda f: f.mtime, reverse=True)

    return FindResult(loadable=loadable, excluded=excluded)
