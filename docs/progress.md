# Progress Log

## 2026-04-12 — Scaffold: MCP unit test loop + key transport findings

### Clarification on Phase 0 (important)

**Phase 0 = MCP server visible and callable from llama.cpp** — either through the
WebUI (tool appears in the UI and can be invoked in a chat) or via the
`/v1/chat/completions` API triggering a tool call that goes through the MCP server.
A passing Python-client unit test alone does NOT constitute Phase 0.

### What was built today

- `test_script/hello_server.py` — trivial FastMCP server, single `hello_world` tool,
  runs as SSE HTTP server on configurable port (default 9090).
- `test_script/test_mcp.py` — unit-level smoke test: spawns the server, connects via
  MCP Python client, calls the tool, asserts the result. **Green, but this is
  pre-Phase 0 scaffolding, not the Phase 0 goal itself.**
- `pyproject.toml` — deps: mcp, Pillow
- `.venv` — mcp 1.27.0 + pillow 12.2.0 installed

### Key findings (resolved implementation plan open questions)

**Transport**: The llama.cpp WebUI MCP client speaks HTTP, not stdio. FastMCP
`transport="sse"` runs a uvicorn/starlette SSE server; the WebUI connects to
`http://127.0.0.1:<port>/sse`. Streamable HTTP is also supported at `/mcp`.

**MCP config injection**: `--webui-config-file <path>` (or `--webui-config <json>`)
pre-seeds WebUI localStorage settings at startup. The `mcpServers` key takes a
JSON array: `[{"url": "http://...", "enabled": true, "name": "..."}]`.

**DNS rebinding protection**: FastMCP auto-enables `TransportSecurityMiddleware`
for localhost. When the WebUI (port 8080) connects to the MCP server (port 9090),
this may reject the request. Likely fix: `transport_security=None` in the FastMCP
constructor, or `useProxy: true` in the mcpServers entry (routes through
llama-server's CORS proxy, requires `--webui-mcp-proxy` flag).

### Dependency versions (installed in .venv)

- `mcp==1.27.0`, `pillow==12.2.0`
- `uvicorn`, `starlette`, `httpx` (pulled in by mcp)

---

## 2026-04-12 — Phase 0 complete

### What was built

- `test_script/start_llamacpp.py` — starts llama-server with `--jinja --webui-mcp-proxy
  --webui-config-file`, pre-seeding the MCP server URL into WebUI settings.
  mmproj is optional (omit for tool-only testing).
- `test_script/test_mcp.py` updated — full agentic loop:
  1. Checks llama-server is up (start separately via start_llamacpp.py)
  2. Spawns hello_server.py
  3. Fetches MCP tool schema, converts to OpenAI format
  4. POST /v1/chat/completions → gets `finish_reason: tool_calls`
  5. Calls MCP tool, verifies result is "hello from mcp"
  6. POST round 2 with tool result → final response
  **Currently green.**

### Key findings

**Gemma 3 tool calling broken**: Gemma 3 IT does not produce proper OpenAI
`tool_calls` JSON even with `--jinja`. Narrates the call in text. Not suitable
for automated testing.

**Qwen3 4B works**: `Qwen_3_4b-Q8_0.gguf` with `--jinja` produces correct
`finish_reason: tool_calls`. Loads in ~6s. Use for all test loop iterations.

**Qwen3 thinking mode**: Round 2 may return empty `content` with text in
`reasoning_content`. Test handles both fields.

**mmproj must match model**: Passing a Gemma mmproj to a non-Gemma model crashes
the server. Made mmproj optional in start_llamacpp.py.

**DNS rebinding**: FastMCP wildcard patterns cover cross-port WebUI→MCP
connections — no action needed.

---

---

## 2026-04-12 — WebUI transport investigation + test script update

### What was done

- **README.md** written — quick start, auth design, model table, Claude Code skills,
  Phase 2 roadmap.
- Investigated manual WebUI MCP connection (user trying to set URL + auth header
  in the settings dialog without using `start_llamacpp.py`).
- Switched MCP server from `transport="sse"` to `transport="streamable-http"`.
  Reason: the llama-server proxy is hardcoded to POST (Streamable HTTP); SSE
  (`GET /sse`) can never work through it.
- Added `transport_security=None` to the FastMCP constructor to stop
  `TransportSecurityMiddleware` from rejecting the proxy's Origin header.
- **WebUI connection confirmed working** when:
  - Browser opens llama at `http://127.0.0.1:8080` (not `0.0.0.0`)
  - MCP URL set to `http://127.0.0.1:9090/mcp`
  - Proxy enabled
  - `Authorization: Bearer <token>` header set
- Updated `test_script/test_mcp.py` from `sse_client` / `/sse` to
  `streamablehttp_client` / `/mcp`. Test is green.
- Wrote `docs/webui_transport.md` — full error log with root causes for each
  failed attempt and the unresolved e2e testing problem.

### Key finding: test script is NOT true e2e

The current `test_mcp.py` handles the MCP tool loop itself — it connects
directly to `:9090` to fetch schemas and call tools, and only uses llama-server
to run the model. llama-server never contacts the MCP server.

This validates the model's `tool_calls` JSON format and MCP server response,
but NOT that llama-server can autonomously invoke MCP tools.

True e2e: test sends plain message to `:8080`, llama-server connects to `:9090`
itself, returns final answer. Open question: does `/v1/chat/completions` support
autonomous MCP calling when pre-configured via `--webui-config-file`, or does
that only wire up the WebUI JS?

---

---

## 2026-04-12 — True E2E test green

### What was built

- `test_script/probe_e2e.py` — investigation script that confirmed:
  - `POST /v1/chat/completions` with no `tools:` field does NOT trigger
    autonomous MCP calling. llama-server has no API-level MCP awareness.
  - `--webui-config-file` only pre-seeds WebUI localStorage; the `/v1/chat/completions`
    endpoint is a plain OpenAI-compatible API.
  - **The CORS proxy endpoint is `/cors-proxy?url=<target>`** (GET + POST).
    Enabled by `--webui-mcp-proxy`. Forwards all headers; `x-proxy-header-*`
    prefixed headers have that prefix stripped before forwarding.

- `test_script/test_e2e.py` — true E2E test. Test script only talks to `:8080`.
  llama-server makes the TCP connection to `:9090`. Green twice.

  Architecture:
  - `POST :8080/cors-proxy?url=:9090/mcp` — MCP initialize + list_tools + call_tool
  - `POST :8080/v1/chat/completions` — model inference (rounds 1 and 2)
  - `McpSession` class wraps raw JSON-RPC (no mcp-sdk dependency for transport)

- Updated `docs/testing.md` — new architecture diagram, updated quick-start.

### Key findings

**No autonomous MCP in llama-server API**: The API endpoint has no MCP loop.
MCP tool orchestration lives entirely in WebUI JS (and in our test script).

**CORS proxy is the right abstraction**: `/cors-proxy?url=<target>` is exactly
what the WebUI JS uses. Using it in tests gives true coverage of the proxy path.

**MCP streamable-http without the SDK**: `initialize` → save `Mcp-Session-Id`
header → `tools/list` → `tools/call`. Response is JSON or SSE; simple calls
return JSON. The session ID must be passed in subsequent requests.

---

---

## 2026-04-12 — Phase 2 design complete; Qwen3VL-8B confirmed

### What was done

- Full Phase 2 spec written in `docs/implementation.md` — see that file for all
  detail. Summary of key decisions:

  **Tools**: `browser_find` + `browser_read` (replaces old list_dir/read_file).
  `browser_find` is a `find(1)`-inspired search with composable criteria.

  **UX numbering**: 1–3 load file, 0 shows excluded files, 4–6 reserved for
  future pagination.

  **MIME detection**: Python `mimetypes` stdlib only — no `file(1)` subprocess.
  Files with unrecognised extension → excluded (problems list).

  **Capability mode**: `--text-only` flag excludes images. Default: text + pdf +
  image. MCP server never queries the LLM for capability — deliberate design.

  **Size limits**: `MAX_OUTPUT_BYTES=32KB` caps *extracted text output* (not
  source size) for text and PDF. Images are never excluded by size — only by
  unsupported type or `--text-only`. `MAX_IMAGE_SIDE=1280` is for transfer
  speed, not context (vision encoder has fixed patch budget).

  **PDF**: text extraction only via `pypdf`. Scanned PDFs get a warning.
  PDF-as-image path exists in the WebUI attachment pipeline but not for MCP
  tool results.

  **New dep**: `pypdf`. Pillow already present.

- **Qwen3VL-8B-Instruct confirmed**: vision + tool calling both green.
  `test_mcp.py` PASS with `vision: true`. Loads in ~25s.
  Set as `chat_tools_vision` in `env.yaml`.

- Created `browser` branch for Phase 2 implementation.

### Test content

`mcp_content/` → symlink to `~/Downloads/docs` (= `env.yaml` `mcp.doc_root`).
Contains: JPEG/PNG/WebP images, `hello.txt`. Use for all browser tool tests.

---

---

## 2026-04-12 — Phase 2 implementation complete

### What was built

- `mime_detect.py` — `detect_mime(path)` (stdlib mimetypes + extras for .webp/.yaml/.toml),
  `mime_category(mime)` → `'text' | 'image' | 'unsupported'`
- `fs.py` — `safe_resolve` (path traversal guard), `FileInfo` dataclass, `find_files`
  (recursive walk with name glob, time/size filters, loadable/excluded split)
- `content.py` — `read_text` (UTF-8/latin-1 decode + truncate), `read_pdf` (pypdf, scanned
  PDF warning), `read_image` (Pillow resize + FastMCP `Image` return)
- `config.py` — shared `build_parser()` with `--base-dir`, `--text-only`, thresholds
- `server.py` — `browser_find` + `browser_read` MCP tools. Uses `FastMCP.Image`
  for image returns (annotated `Any` since `str | Image` breaks Pydantic schema gen).
- `test_script/test_browser.py` — direct MCP test (no llama-server required).
  Tests: list_tools, browser_find (all/text/image/glob/show_problems),
  browser_read (text, image, PDF, traversal guard). **Green.**
- `test_script/start_mcp.py` — updated to pass `--base-dir` (from `MCP_BROWSER_BASE`)
  and `--text-only` (from `MCP_TEXT_ONLY`) in browser mode.
- `pypdf` installed in `.venv`.

### Key findings

**FastMCP `str | Image` return annotation fails**: Pydantic can't generate a schema
for `Image` in a union. Fix: annotate `browser_read` as `-> Any`. FastMCP's
`_convert_to_content()` handles `Image` instances correctly at runtime regardless.

**FastMCP `Image` constructor**: `Image(data=bytes, format="jpeg")` — format is the
extension string (lowercase), not MIME type. It computes `mimeType` as `image/{format}`.

**`show_problems` with no excluded files**: returns `"No excluded files."` — mcp_content
has no unsupported-type files currently (all are images/text/PDF).

### Test command

```bash
.venv/bin/python test_script/test_browser.py
# uses port 9091, base_dir=mcp_content/
```

---

---

## 2026-04-12 — Restructure to src/dkv/mcp package

### What was done

- Moved all browser modules into `src/dkv/mcp/` Python package:
  - `__main__.py` (entry point, was `server.py` + `mcp_server_main.py`)
  - `config.py`, `mime_detect.py`, `fs.py`, `content.py`
  - Internal imports made relative (`from .mime_detect import …` etc.)
- Run command: `PYTHONPATH=src python -m dkv.mcp [flags]`
- Removed root-level `server.py`, `mcp_server_main.py`, `config.py`,
  `content.py`, `fs.py`, `mime_detect.py`.
- `test_script/test_browser.py` → `test_script/test_mcp.py` (git mv after
  removing old hello_world test).
- `test_script/start_mcp.py` — simplified to one mode, invokes `-m dkv.mcp`
  with `PYTHONPATH=src`.
- `requirements.txt` — added `pypdf>=4.0.0`.
- Updated: `docs/testing.md`, `docs/auth.md`, `docs/implementation.md`,
  `.claude/skills/start-mcp/SKILL.md`, `.claude/skills/test-mcp/SKILL.md`.
- All tests green after restructure.

### Test command

```bash
.venv/bin/python test_script/test_mcp.py
```

---

---

## 2026-04-12 — WebUI image display investigation (fileserve branch, rolled back)

### What was attempted

Explored three approaches to make images visible in the llama.cpp WebUI result pane
after a `browser_find` call. All failed for the same root cause.

**Approach 1 — HMAC-signed `/files/` endpoint**
Added `@mcp.custom_route("/files/{sig}/{path:path}")` to serve files unauthenticated
but protected by HMAC-SHA256 signed URLs (hour-bucket time-boxing, 1–2 hr validity).
Added a "Link" column to the `browser_find` table pointing to these URLs.
**Result**: URLs are visible in the raw result pane and *do* open images when clicked
directly (HTTP 200 confirmed in logs). However the model strips URLs from its reply —
trained not to reproduce URLs it didn't generate. So the clickable link never appears
in the rendered chat.

**Approach 2 — Fenced code block output**
Wrapped `browser_find` output in ` ``` ` hoping the model would echo it verbatim.
**Result**: Model did not echo the code block — it still summarised the content in its
own words, stripping the URLs.

**Approach 3 — Inline thumbnails as `ImageContent` blocks**
`browser_find` returned `[str, Image, Image, ...]` (text listing + 256px thumbnails).
FastMCP's `_convert_to_content` supports mixed lists (line 522 of `func_metadata.py`).
**Result**: llama-server rejected the response with `"Upstream LLM error: Failed to
load image or audio file"`. llama-server does not support `ImageContent` blocks in
tool *results* — only in user/system messages.

### Root cause

The llama.cpp WebUI renders tool call results as a monospace text block — no markdown,
no images, no clickable links. The model's reply text *does* render markdown, but the
model strips URLs and does not echo code blocks verbatim. There is no path from a tool
result to a rendered image in the WebUI chat with the current llama-server version.

### What was kept

Nothing. The branch was rolled back to `browser` and deleted.

### Cautionary notes for future attempts

- **`ImageContent` in tool results is not supported by llama-server.** Only works in
  user/assistant messages. Do not try returning `Image` objects from `browser_find`.
- **Model strips bare URLs from tool results.** Any URL placed in the text output of
  a tool will not appear in the model's reply.
- **Fenced code blocks are not echoed verbatim.** The model summarises and reformats.
- **The `/files/` HMAC endpoint does work** for direct access (browser tab, curl).
  If a future llama-server version exposes tool result links as clickable anchors, the
  signed-URL approach is the right one to revisit. See the `fileserve` branch commit
  `791b2be` for the implementation.

---

## Next session: Manual WebUI test

**Pick up here**:

1. [ ] Start llama-server + MCP browser server:
   ```bash
   LLAMA_MODEL=~/shared/models/Qwen3VL-8B-Instruct-Q8_0.gguf \
   LLAMA_MMPROJ=~/shared/models/mmproj-Qwen3VL-8B-Instruct-F16.gguf \
   .venv/bin/python test_script/start_llamacpp.py --mcp-url http://127.0.0.1:9090/mcp

   MCP_BROWSER_BASE=mcp_content .venv/bin/python test_script/start_mcp.py browser
   ```
2. [ ] Open WebUI, verify `browser_find` + `browser_read` appear as tools
3. [ ] Test: ask model to list files, then read an image — verify it renders inline
4. [ ] Test: ask model to read the PDF — verify text extraction appears
5. [ ] Optionally add an unsupported file type (e.g. `.mp4`) to test `show_problems`

---

## 2026-04-12 — WebUI manual test: full loop confirmed working

### What was verified

- `browser_find types=image` → model lists files with names/sizes/types in reply ✓
- User picks number → model calls `browser_read` → image renders inline in WebUI ✓
- Full loop: find → pick → read → display, end-to-end in llama.cpp WebUI

### Key findings

**mmproj is required**: llama-server must be started with `--mmproj` for image tool
results to work. Without it, `browser_read` on an image returns `ImageContent` which
llama-server rejects with "Failed to load image or audio file".

**Model needs instruction to list files**: Without explicit guidance in the tool
docstring, the model summarises ("3 files found, which?") rather than listing names.
Fix: added "Always repeat the file list in your reply" to `browser_find` docstring.

**Image renders inline**: After `browser_read` returns an `ImageContent` block, the
WebUI displays it inline below the result box — no extra steps needed.

### Working llama-server command

```
llama-server \
  -m ~/shared/models/Qwen3VL-8B-Instruct-Q8_0.gguf \
  --mmproj ~/shared/models/mmproj-Qwen3VL-8B-Instruct-F16.gguf \
  --jinja --webui-mcp-proxy --host 0.0.0.0 --port 8080
```

---

## 2026-04-12 — WebP conversion fix + session wrap-up

### What was fixed

**WebP (and GIF) → JPEG conversion in `browser_read`**: llama-server only accepts
`image/jpeg` and `image/png` in tool result `ImageContent` blocks. Returning WebP
caused "Upstream LLM error: Failed to load image or audio file". Fix in `content.py`:
always output JPEG for non-PNG formats, stripping RGBA alpha channel as needed.

### Current state

- Phase 2 fully working end-to-end in the WebUI
- `browser_find` lists files, model echoes the list, user picks a number
- `browser_read` loads text/PDF/image; image renders inline in WebUI
- WebP, GIF, etc. auto-converted to JPEG for llama-server compatibility
- All e2e tests green (run with `--no-proxy` for quick check, full proxy+vision needs llama-server with `--mmproj`)

### Branch state

- `browser` — active development branch, all Phase 2 work
- `dead_end_images_and_links` — rolled-back attempt to show images in browser_find listing via HMAC signed URLs + inline thumbnails (see notes in progress log above)
- `main` — Phase 0 only (hello-world MCP)

### Pick up here next session

1. [ ] Consider Phase 3 features (pagination, subdirectory navigation, search filters UI)
2. [ ] Consider merging `browser` → `main` if Phase 2 is considered stable
3. [ ] Add a WebP fixture to `test_content/` and e2e test for format conversion
4. [ ] Optionally limit context size (`-c`) when starting with Qwen3VL-8B to save VRAM

---

## 2026-04-13 — Test infra cleanup (`cleanup` branch)

### What was done

Major overhaul of `test_script/` — no changes to `src/dkv/mcp`.

**Scripts renamed and restructured:**
- `start_llamacpp.py` → `test_script/llamacpp.py` (start/stop/status subcommands)
- `start_mcp.py` → `test_script/mcp.py` (start/stop/status subcommands)
- `test_content/generate.py` → `test_script/generate.py`
- `test_script/__init__.py` added — makes `test_script` a proper package (enables relative imports, satisfies PyRight)

**`env.yaml` consolidated:**
- `models.default` → `Qwen3VL-8B-Instruct-Q8_0.gguf` (single default)
- `server.ctx_size: 16384` added
- `mcp.doc_root: test_content` — no more ~/Downloads/doc

**Single MCP instance:** Eliminated 9090/9091 split. `test_mcp.py` imports `mcp` and calls `do_start()`/`do_stop()` directly — no subprocess, no separate port.

**Shared utilities in `_util.py`:**
- `kill_tracked()` — SIGTERM + SIGKILL fallback (uvicorn holds connections during tests)
- `build_arg_parser()` — deduplicates 11-line argparse block from both `main()` functions

**Skills simplified:**
- `start-llamacpp` → `llamacpp` (git mv), `start-mcp` → `mcp` (git mv)
- Each skill is now just the invocation command — no lifecycle docs in skills
- `test-mcp` skill stripped to essentials

**Removed `--DANGER-disable-auth`** from all skills, scripts, and docs (README, auth.md).

**generate.py:** Dropped `FONT_PATH` hardcoding; uses `ImageFont.load_default(size=)` (Pillow 10+ FreeTypeFont).

**`requirements.txt`:** Added `pyyaml>=6.0.0`.

### Invocation

```bash
.venv/bin/python -m test_script.llamacpp start   # start llama-server
.venv/bin/python -m test_script.mcp start        # start MCP server
.venv/bin/python -m test_script.test_mcp         # run e2e tests
```

### Pick up here

1. [ ] Close PyCharm, run `inspect.sh` on `src/dkv/mcp` to get the Problems list, fix warnings
2. [ ] Merge `cleanup` → `browser` when warnings are addressed
3. [ ] Then consider merging `browser` → `main`
