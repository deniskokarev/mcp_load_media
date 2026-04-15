# MCP Browser — Implementation Strategy
date: 2026-04-12
status: Phase 0 + 1 complete · Phase 2 in design

---

## Technology choice: Python + `mcp` SDK

Use Python. Rationale:
- PIL/Pillow for image resizing
- `mimetypes` stdlib + `file(1)` for MIME detection
- `pypdf` for PDF text extraction
- `mcp` SDK is the reference implementation

---

## Security: path restriction

All operations must resolve to an absolute path under `BASE_DIR`:

```python
def safe_resolve(path: str, base: Path) -> Path:
    resolved = (base / path).resolve()
    if not resolved.is_relative_to(base):
        raise ValueError(f"Path escapes base dir: {path}")
    return resolved
```

Never accept absolute paths from the LLM directly — always join with `base` first.

---

## Phase 0 + 1 — COMPLETE

Full agentic loop green. See `docs/progress.md` for details.

- `src/dkv/mcp/` — MCP server package (`browser_find` + `browser_read` tools, bearer-token auth)
- `test_script/test_mcp.py` — true e2e via llama-server CORS proxy
- `test_script/start_llamacpp.py` / `start_mcp.py` — process management
- `.claude/skills/` — slash commands for Claude Code

---

## Phase 2 — `mcp_browser` implementation

### Module layout

```
src/dkv/mcp/
  __main__.py    entry point + browser_find / browser_read MCP tools
  config.py      CLI args, size thresholds, build_parser()
  mime_detect.py MIME detection via stdlib mimetypes
  fs.py          safe_resolve, find_files, FileInfo dataclass
  content.py     read_text, read_image (Pillow), read_pdf (pypdf)
```

Run from repo root:

```bash
PYTHONPATH=src .venv/bin/python -m dkv.mcp [--base-dir DIR] [--text-only] ...
```

### Dependencies

`pypdf` — PDF text extraction (pure Python, lightweight).
`Pillow` — image resizing before encoding.
Both in `requirements.txt`.

---

### Capability mode

```bash
python -m dkv.mcp                 # default: text + pdf + image
python -m dkv.mcp --text-only     # text + pdf only; images excluded
```

`--text-only` is the right flag for models loaded without vision (`--mmproj`).
The MCP server has no way to query model capabilities at runtime — this is a
deliberate design choice to avoid the server reaching back to the LLM
infrastructure. See `docs/auth.md` for the traffic flow rationale.

---

### MIME detection

```python
mime, _ = mimetypes.guess_type(path)
# returns None for extensionless or unrecognised files — treated as excluded
```

Python stdlib only. Files with no recognised extension are classified as
unsupported and appear in the problems list.

User-facing categories derived from MIME:

| Category | MIME patterns |
|----------|--------------|
| `text` | `text/*`, `application/json`, `application/xml`, `application/pdf`, `application/msword`, `application/vnd.openxmlformats-officedocument.*` |
| `image` | `image/*` |
| `all` | both (default) |

`--text-only` mode removes `image` from all lookups.

---

### `browser_find` tool

Find files under a directory with filtering and sorting. Returns top 3 results
as a markdown table. Designed after the `find(1)` philosophy — composable
criteria, predictable output.

**Parameters:**

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `path` | str | `MCP_BROWSER_BASE` | Directory to search |
| `types` | str | `"all"` | `"text"`, `"image"`, `"all"` |
| `name` | str | `"*"` | Glob pattern, e.g. `"*.py"`, `"report*"` |
| `newer_than` | str | — | Max age: `"2h"`, `"3d"`, `"1w"` |
| `older_than` | str | — | Min age: same format |
| `min_size` | str | — | e.g. `"10k"`, `"2m"` |
| `max_size` | str | — | same format |
| `show_problems` | bool | `false` | Return excluded files instead of results (user replies `0`) |

Sort: always by `mtime` descending (newest first).

**Normal output** (`show_problems=false`):

```
| # | File | Type | Size | Modified | Note |
|---|------|------|------|----------|------|
| 1 | report.pdf | PDF | 340 KB | 2h ago | |
| 2 | photo.jpg | JPEG | 2.1 MB | 1d ago | ↓ resized to 1280px on load |
| 3 | notes.txt | text | 12 KB | 3d ago | |

47 files matched · 12 excluded (8 too large, 4 unsupported type)
Reply 1–3 to load · 0 to inspect excluded files · 4–6 next page (future)
```

**Problems output** (`show_problems=true`):

```
| # | File | Type | Size | Problem |
|---|------|------|------|---------|
| 1 | video.mp4 | video/mp4 | 800 MB | unsupported type |
| 2 | meeting.m4a | audio/mp4 | 120 MB | unsupported type |
| 3 | archive.zip | application/zip | 2.1 GB | unsupported type |

Showing top 5 of 12 excluded files.
```

**Classification logic:**

A file is *loadable* (appears in normal results) if:
- Its MIME category matches `types`
- For images: any size — large images are downsampled on load, never excluded
- For text/PDF: always loadable — output is truncated to `MAX_OUTPUT_BYTES`
  with a notice; source file size is not a disqualifier

A file is *excluded* (appears only in problems output) if:
- MIME is unrecognised or in an unsupported category (e.g. `video/*`, `audio/*`)
- `--text-only` mode and file is an image

---

### `browser_read` tool

Load a single file into context. The LLM carries the full path from the
`browser_find` table — no session state needed.

**Parameters:**

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `path` | str | required | Full path from `browser_find` result |
| `max_image_side` | int | `MAX_IMAGE_SIDE` | Override max pixel dimension |

**Dispatch by MIME:**

| Type | Behaviour |
|------|-----------|
| `text/*` | Read bytes, decode, truncate to `MAX_OUTPUT_BYTES` → text token context |
| `application/pdf` | pypdf text extraction → truncate to `MAX_OUTPUT_BYTES` → text token context. If extraction yields < 100 chars for a file > 10 KB, warn: `"appears to be a scanned PDF with no text layer"` |
| `image/*` | Pillow open → resize if `max(w,h) > MAX_IMAGE_SIDE` → base64 data URI → **vision encoder** (fixed patch budget, does not consume text-token context) |
| other | Error: unsupported type |

PDF does **not** go through the vision encoder — text extraction only. Scanned
PDFs (no text layer) return a warning.

For comparison, the llama.cpp WebUI handles user-uploaded PDFs entirely in the
browser via PDF.js: text extraction by default, or page-by-page canvas rendering
to PNG data URIs when `pdfAsImage` is enabled and a vision model is active. That
path is unavailable to MCP tool results — the `pdfAsImage` setting only applies
to the file-attachment pipeline, not agentic tool responses.

Image resize: scale uniformly so the longer side equals `MAX_IMAGE_SIDE`.
Aspect ratio preserved, no upscaling.

---

### Thresholds (defaults, all overridable via CLI)

| Constant | Default | Applies to | Description |
|----------|---------|------------|-------------|
| `MAX_OUTPUT_BYTES` | 32 KB | text, PDF | Max *extracted text* sent to the LLM. Source file size is irrelevant — a 50 MB scanned PDF may extract to nothing; a 500 KB paper may extract to 200 KB. Truncate with notice: `(truncated at 32 KB — page 6 of 112)` |
| `MAX_IMAGE_SIDE` | 1280 px | image | Max pixel dimension before encoding. Images don't consume text-token context — vision models process pixels through a fixed-budget encoder regardless of file size. Resize is for transfer speed and prefill latency, not context limits. Aspect ratio preserved, no upscaling |
| `TOP_N` | 3 | find | Results shown in normal output |
| `BAD_N` | 5 | find | Results shown in problems output |

`MAX_PDF_PAGES` is intentionally absent — page count is a poor proxy for text
volume. Extract all pages, then truncate the text output to `MAX_OUTPUT_BYTES`.

---

### Build order (completed)

1. `mime_detect.py` — `detect_mime(path)`, `mime_category(mime)`
2. `fs.py` — `safe_resolve`, `FileInfo` dataclass, `find_files`
3. `content.py` — `read_text`, `read_pdf`, `read_image`
4. `config.py` — CLI args, threshold constants
5. `__main__.py` — `browser_find` tool
6. `__main__.py` — `browser_read` tool
7. `test_script/test_mcp.py` — e2e browser tool tests via CORS proxy
8. Manual WebUI test: images render inline, PDF text extracts cleanly

---

### What is out of scope for Phase 2

- Word / Excel / ODT extraction (shown as unsupported in problems)
- Recursive symlink traversal
- Pagination beyond top-3 / top-5
- OAuth / cloud storage (Google Drive, GitHub) — requires upstream WebUI work
