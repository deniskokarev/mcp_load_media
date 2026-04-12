# MCP Browser — Implementation Strategy
date: 2026-04-12
status: planning

---

## Technology choice: Python + `mcp` SDK

Use Python. Rationale:
- PIL/Pillow available for image resizing (a hard requirement given the file size caveat)
- `mimetypes` stdlib handles MIME detection without extra deps
- `mcp` SDK (`pip install mcp`) is the reference implementation — stdio transport is trivial to wire up

---

## Project layout

```
mcp_browser/
├── server.py          # entry point, tool definitions
├── fs.py              # filesystem logic (list, read, security checks)
├── image.py           # resize + base64 encode
├── config.py          # base_dir, max_image_bytes, allowed extensions
└── pyproject.toml     # deps: mcp, Pillow
```

---

## Security: path restriction

All operations must resolve to an absolute path and confirm it is under `BASE_DIR`:

```python
def safe_resolve(path: str, base: Path) -> Path:
    resolved = (base / path).resolve()
    if not resolved.is_relative_to(base):
        raise ValueError(f"Path escapes base dir: {path}")
    return resolved
```

Never accept absolute paths from the LLM directly — always join with `base` first.

---

## `browser_list_dir` — implementation detail

Return a numbered list (per the UX recommendation) with type hints so the model knows what `browser_read_file` will do:

```
1. [DIR]   photos/
2. [IMG]   photo.jpg        (1.2 MB)
3. [IMG]   banner.png       (340 KB)
4. [TXT]   notes.txt        (4 KB)
5. [FILE]  data.csv         (88 KB)
```

Tags: `[DIR]`, `[IMG]` (image/*), `[TXT]` (text/*), `[FILE]` (everything else).

---

## `browser_read_file` — implementation detail

```python
MAX_IMAGE_BYTES = 4 * 1024 * 1024  # 4 MB after resize

def read_file(path: str) -> list[dict]:
    p = safe_resolve(path, BASE_DIR)
    mime, _ = mimetypes.guess_type(str(p))
    if mime and mime.startswith("image/"):
        data = encode_image(p, max_bytes=MAX_IMAGE_BYTES)
        return [{"type": "image", "data": data, "mimeType": mime}]
    else:
        return [{"type": "text", "text": p.read_text(errors="replace")}]
```

Image resize logic (`image.py`): open with Pillow, scale down by 0.7× until
`len(base64(bytes)) < max_bytes`, then encode. Keep aspect ratio, no upscaling.

---

## Transport: stdio (simplest)

llama.cpp WebUI MCP settings accept a `command` array — no HTTP server needed:

```json
{
  "mcpServers": {
    "browser": {
      "command": ["python", "/path/to/mcp_browser/server.py"],
      "env": { "MCP_BROWSER_BASE": "/home/dkv" }
    }
  }
}
```

`BASE_DIR` reads from `MCP_BROWSER_BASE` env var, defaulting to `$HOME`.

---

## `browser_list_dir` — revised UX: markdown table

Instead of a plain numbered list, return a GFM markdown table. Each image row
gets a small inline thumbnail (tiny base64 data URI) and a `file://` link so
the user can click to open the file natively:

```markdown
| # | Type | Name | Size |
|---|------|------|------|
| 1 | ![](data:image/png;base64,<thumbnail>) | [photo.jpg](file:///home/dkv/Downloads/docs/photo.jpg) | 1.2 MB |
| 2 | 📄 | [notes.txt](file:///home/dkv/Downloads/docs/notes.txt) | 4 KB |
```

Thumbnail generation: resize to ~48×48 px with Pillow, encode as JPEG at low
quality (~40) — keeps the thumbnail under ~1 KB. Non-image rows use a plain
emoji icon. If the user replies with a row number, the LLM calls
`browser_read_file` with the corresponding filename.

---

## Clarification needed: enabling MCP server via API / config

**Open question**: does llama.cpp expose a REST endpoint or server-startup JSON
config to register MCP servers programmatically (without the WebUI settings UI)?

Things to investigate when starting implementation:
- `GET /props` — check if it returns current MCP server list
- `POST /props` or similar — check if MCP config can be pushed at runtime
- llama.cpp `--mcp-config <file>` flag — server-startup JSON that pre-registers
  MCP servers (likely path: `tools/server/utils/mcp_server_manager.*`)
- If a startup config file exists, the test harness can write it before launching
  llama.cpp and avoid the WebUI settings entirely

This is a **blocker for the test loop** — resolve before writing any test scripts.

---

## Overall plan

### Phase 0 — Close the testing loop (FIRST PRIORITY)

**This is the main ingredient.** Everything else depends on being able to drive
llama.cpp and the MCP server programmatically without a browser.

Goals:
- Start/stop llama.cpp and the MCP server from scripts (or Claude autonomously)
- Confirm MCP tools are registered — either via a `/props`-style endpoint or by
  running `mcp dev` against the server process directly
- Send a chat completion to llama.cpp (`POST /v1/chat/completions`) that triggers
  a tool call, verify the tool result comes back

Approach:
- Write a small `scripts/test_hello.py` that exercises a trivial MCP server
  (`hello_world` tool returning `"hello"`) end-to-end through the llama.cpp API
- No WebUI interaction — pure HTTP. If it works via API it works in the WebUI.
- The MCP server at this stage: single file, no deps beyond `mcp` SDK

Deliverable: a passing `test_hello.py` that can be re-run after any change.

### Phase 1 — Commit foundation

Once the test loop is green:
- Commit the trivial MCP server + test scripts as a clean baseline
- This is the reusable scaffold for all future MCP servers

### Phase 2 — `mcp_browser` implementation

- `browser_list_dir`: markdown table with inline thumbnails + `file://` links
- `browser_read_file`: image → MCP image content block; text → text block
- User selects by number → LLM calls read tool → image renders inline in WebUI
- Iterate against the test loop scripts until both tools behave correctly

---

## Build order

1. **Resolve MCP-via-API question** — find the config/endpoint mechanism
2. `scripts/start_llamacpp.sh` + `scripts/start_mcp.sh` — process management
3. `scripts/test_hello.py` — trivial end-to-end test against `hello_world` tool
4. Green test loop → git commit (foundation)
5. `config.py` + `fs.py` (path safety, listing)
6. `image.py` (Pillow thumbnail + full-size resize + encode)
7. `server.py` — `browser_list_dir` with markdown table output
8. `server.py` — add `browser_read_file`
9. Extend `test_hello.py` (or new script) to exercise both browser tools
10. Tune image sizes; verify inline rendering in WebUI as final check

---

*We'll proceed from the actual project folder in PyCharm.*
