# Testing Strategy

The test suite exercises the full MCP→llama.cpp pipeline from the command line —
no browser required. All traffic routes through the llama-server CORS proxy,
mirroring exactly what the WebUI JavaScript does.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  test_script/test_mcp.py                                     │
│                                                              │
│  1. generate_all()   — create test_content/ fixtures         │
│  2. _mcp.do_start()  — spawn dkv.mcp on port from env.yaml  │
│                                                              │
│  3. POST /cors-proxy?url=:9090/mcp  (initialize)         ─┐ │
│  4. POST /cors-proxy?url=:9090/mcp  (tools/list)         ─┤ │
│  5. POST /cors-proxy?url=:9090/mcp  (tools/call …)       ─┤ │
│  6. POST /v1/chat/completions  (LLM reads file/image)    ─┘ │
│                                                              │
│  7. _mcp.do_stop()   — kill dkv.mcp                         │
└────────────────────────────────────┬─────────────────────────┘
                                     │  all TCP to :8080
                                     ▼
                        ┌─────────────────────┐
                        │   llama-server      │  :8080
                        │   (vision model)    │
                        └──────┬──────────────┘
                               │  /cors-proxy → TCP to :9090
                               ▼
                        ┌─────────────────────┐
                        │   dkv.mcp server    │  :9090
                        │   base_dir=test_content/
                        └─────────────────────┘
```

`test_mcp.py` manages the MCP server lifetime itself — start before tests,
stop in a `finally` block. llama-server must already be running.

In `--no-proxy` mode, test_mcp.py connects directly to `:9090` and skips the
LLM vision tests (no llama-server required).

---

## Test modules

| Module | Role |
|--------|------|
| `test_mcp.py` | E2E test runner — owns the test lifecycle |
| `generate.py` | Generates binary fixtures in `test_content/` |
| `mcp.py` | MCP server manager (start/stop/status subcommands) |
| `llamacpp.py` | llama-server manager (start/stop/status subcommands) |
| `_util.py` | Shared: PID file management, argparse factory |
| `__init__.py` | Makes `test_script` an importable package |

### `test_mcp.py`

Entry point for the test suite. Reads config from `env.yaml` (MCP port, llama
URL). Calls `generate.generate_all()` on startup, then calls `_mcp.do_start()`
to launch a fresh MCP instance pointed at `test_content/`. Runs all test
functions, then calls `_mcp.do_stop()` in a `finally` block.

MCP calls go through `McpSession`, a thin JSON-RPC wrapper that posts to
`/cors-proxy?url=:9090/mcp` (or directly to `:9090` in `--no-proxy` mode).
LLM calls go directly to `/v1/chat/completions`.

### `generate.py`

Creates binary test fixtures that would be impractical to commit (large images,
PDFs, random binary blobs). Called automatically by `test_mcp.py` if any fixture
is missing; can also be run manually with `--force` to regenerate everything.

Produces `test_content/`:
- `peter_second.jpg` — 600×400 JPEG (under `MAX_IMAGE_SIDE`), text "Peter The Second"
- `peter_third.jpg` — 2000×1400 JPEG (over limit, resized on read), text "Peter The Third"
- `peter_fourth.pdf` — single-page PDF, text "Peter The Fourth"
- `garbage.mp4` / `garbage.zip` — random bytes, unsupported types (excluded by `browser_find`)

`identity.txt` (text "Peter The Great") is committed to the repo; the rest are
gitignored.

### `mcp.py`

Manages `dkv.mcp` as a background process. Config comes from `env.yaml` (`mcp.port`,
`mcp.doc_root`). Writes PID to `run/mcp.pid`, appends logs to `run/mcp.log`.

`do_start()` kills any tracked instance first, then spawns a fresh one and waits
up to 20 s for the `/mcp` endpoint to return HTTP 200 or 401.

### `llamacpp.py`

Manages llama-server as a background process. Config comes from `env.yaml`
(`server.port`, `server.model`, `server.mmproj`). Writes PID to `run/llamacpp.pid`,
logs to `run/llamacpp.log`. On start, writes `run/webui_config.json` with the MCP
server URL and bearer token so the WebUI picks them up automatically.

### `_util.py`

Two shared helpers: `build_arg_parser()` (standard `start/stop/status --env --remote`
CLI) and `kill_tracked()` (SIGTERM → SIGKILL with timeout, removes PID file).

---

## Test cases

All cases run against `test_content/` via the MCP server.

| Test | What it checks |
|------|----------------|
| `test_tool_listing` | `browser_find` and `browser_read` both appear in `tools/list` |
| `test_browser_find` | Table output for all/text/image/name filters |
| `test_excluded_files` | `garbage.mp4` and `garbage.zip` appear in `show_problems` output |
| `test_read_text` | `identity.txt` → text contains "Peter The Great"; LLM confirms |
| `test_read_pdf` | `peter_fourth.pdf` → extracted text contains "Peter The Fourth" |
| `test_read_medium_image` | `peter_second.jpg` → image block returned; LLM reads "Peter The Second" |
| `test_read_large_image` | `peter_third.jpg` → resized to ≤1280 px; LLM reads "Peter The Third" |
| `test_traversal_guard` | `../../etc/passwd` → Error response (path traversal blocked) |

All tests always run the full stack including LLM assertions. Use the pattern
argument to run a subset, e.g. `"read_*"` or `"traversal_guard"`.

---

## Quick start

**One-time setup** — start llama-server (leave it running between test runs):

```bash
.venv/bin/python -m test_script.llamacpp start
```

See [environment.md](environment.md) for model paths and mmproj requirements.

**Run the tests:**

```bash
.venv/bin/python -m test_script.test_mcp          # all tests
.venv/bin/python -m test_script.test_mcp "read_*" # only read_* tests
```

Or via the slash command (runs all tests):

```
/test-mcp
```

Expected output:

```
Generating test_content/ fixtures...   ← only on first run
Port:     9090
Base dir: .../test_content
...
MCP server started — PID …, waiting for /mcp...
ready — HTTP 401

MCP session (via http://127.0.0.1:8080/cors-proxy)...
  initialize...
  session=…
  list_tools...
  browser_find (all)...
  browser_find (types=text)...
  browser_find (types=image)...
  browser_find (name=identity.txt)...
  browser_find (show_problems) — garbage.mp4 and garbage.zip...
  browser_read identity.txt...
  browser_read peter_fourth.pdf...
  browser_read peter_second.jpg (600×400, under MAX_IMAGE_SIDE)...
  browser_read peter_third.jpg (2000×1400, should be resized to 1280px)...
  path traversal guard...

  8 tests passed.
PASS
```

---

## What the tests do NOT cover

- **WebUI rendering**: inline image display requires a real browser. Verify
  manually: open `http://127.0.0.1:8080`, enable the MCP server in settings,
  ask the model to browse a directory.
- **Vision passthrough**: whether the model sees image content depends on the
  `mmproj` being loaded. The LLM vision tests confirm the model can read text
  from images, but do not verify the WebUI attachment pipeline.
- **Path security edge cases**: `safe_resolve()` boundary conditions — add unit
  tests in `tests/test_fs.py` if edge cases matter.
