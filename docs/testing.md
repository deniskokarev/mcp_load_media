# Testing Strategy

The test suite exercises the full MCP→llama.cpp pipeline as standard Python
`unittest` integration tests. llama-server runs as a subprocess; the MCP
server runs in a thread within the test process.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│  tests/integration.py  (unittest.TestCase)                       │
│                                                                  │
│  setUpClass:                                                     │
│    1. generate_all()      — create test_content/ fixtures        │
│    2. llamacpp.do_start() — spawn llama-server subprocess        │
│    3. build_mcp(...)      — create FastMCP instance              │
│    4. uvicorn.Server      — serve MCP in a daemon thread         │
│                                                                  │
│  per test (setUp):                                               │
│    5. McpSession()        — fresh JSON-RPC session               │
│    6. session.initialize()                                       │
│                                                                  │
│  test body:                                                      │
│    7. POST /cors-proxy?url=:9090/mcp  (tools/list, tools/call) ─┐│
│    8. POST /v1/chat/completions  (LLM reads file/image)        ─┘│
│                                                                  │
│  tearDownClass:                                                  │
│    9. mcp_server.should_exit = True  — stop MCP thread           │
│   10. llamacpp.do_stop()             — stop llama-server         │
└──────────────────────────────────────────┬───────────────────────┘
                                           │  all TCP to :8080
                                           ▼
                              ┌─────────────────────┐
                              │   llama-server      │  :8080
                              │   (vision model)    │
                              └──────┬──────────────┘
                                     │  /cors-proxy → TCP to :9090
                                     ▼
                              ┌─────────────────────┐
                              │   dkv.mcp (thread)  │  :9090
                              │   base_dir=test_content/
                              └─────────────────────┘
```

MCP calls go through the llama-server CORS proxy, mirroring what the WebUI
JavaScript does. The MCP server is started in-process via `build_mcp()` (a
factory function in `dkv.mcp`) served by uvicorn in a daemon thread.

---

## Test modules

| Module | Role |
|--------|------|
| `integration.py` | `unittest.TestCase` — owns the full test lifecycle |
| `generate.py` | Generates binary fixtures in `test_content/` |
| `llamacpp.py` | llama-server subprocess manager (start/stop/status CLI) |
| `_util.py` | Shared: PID file management, argparse factory |
| `__init__.py` | Makes `tests` an importable package |

### `integration.py`

Standard `unittest.TestCase`. `setUpClass` generates fixtures, starts
llama-server, and starts the MCP server in a uvicorn thread via `build_mcp()`.
Each test gets a fresh `McpSession` in `setUp`. `tearDownClass` stops the MCP
thread and llama-server.

MCP calls route through `McpSession`, which POSTs to
`/cors-proxy?url=:9090/mcp`. LLM calls go directly to `/v1/chat/completions`.

Auth is disabled (`auth_disabled=True`) for the in-process MCP instance —
tests don't cover auth. No token file is needed.

### `generate.py`

Creates binary test fixtures that would be impractical to commit (large images,
PDFs, random binary blobs). Called automatically by `setUpClass`; can also be
run manually with `--force` to regenerate everything.

Produces `test_content/`:
- `peter_second.jpg` — 600×400 JPEG (under `MAX_IMAGE_SIDE`), text "Peter The Second"
- `peter_third.jpg` — 2000×1400 JPEG (over limit, resized on read), text "Peter The Third"
- `peter_fourth.pdf` — single-page PDF, text "Peter The Fourth"
- `garbage.mp4` / `garbage.zip` — random bytes, unsupported types (excluded by `browser_find`)

`identity.txt` (text "Peter The Great") is committed to the repo; the rest are
gitignored.

### `llamacpp.py`

Manages llama-server as a background process. Config comes from `env.yaml`
(`server.port`, `server.model`, `server.mmproj`). Writes PID to
`run/llamacpp.pid`, logs to `run/llamacpp.log`. On start, writes
`run/webui_config.json` with the MCP server URL so the WebUI picks it up.

### `_util.py`

Two shared helpers: `build_arg_parser()` (standard `start/stop/status --env --remote`
CLI) and `kill_tracked()` (SIGTERM → SIGKILL with timeout, removes PID file).

---

## Test naming convention

Test methods follow `test_{protocol}_{capability}`, where the protocol prefix
encodes the sequence of service hops (client is implicit between each):

| Prefix | Communication pattern |
|--------|-----------------------|
| `m_`   | client → MCP → client |
| `ml_`  | client → MCP → client → LLM → client |
| `lml_` | client → LLM → client → MCP → client → LLM → client |

The `ctx_load` capability suffix means content is loaded into the LLM context
and the model is asked to interpret it.

---

## Test cases

All cases run against `test_content/` via the in-thread MCP server.

| Test | What it checks |
|------|----------------|
| `test_m_tool_listing` | `browser_find` and `browser_read` both appear in `tools/list` |
| `test_m_browser_find` | Table output for all/text/image/name filters |
| `test_m_excluded_files` | `garbage.mp4` and `garbage.zip` appear in `show_problems` output |
| `test_m_read_pdf` | `peter_fourth.pdf` → extracted text contains "Peter The Fourth" |
| `test_m_traversal_guard` | `../../etc/passwd` → Error response (path traversal blocked) |
| `test_ml_ctx_load_text` | MCP fetches `identity.txt`; LLM confirms "Peter The Great" |
| `test_ml_ctx_load_image_medium` | MCP fetches `peter_second.jpg` (600×400); LLM reads "Peter The Second" |
| `test_ml_ctx_load_image_large` | MCP fetches `peter_third.jpg` resized to ≤1280 px; LLM reads "Peter The Third" |
| `test_lml_ctx_load_text` | LLM given tool schemas; autonomously calls `browser_find` then `browser_read`; returns "Peter The Great" |

---

## Quick start

**One-time setup** — start llama-server (leave it running between test runs):

```bash
.venv/bin/python -m tests.llamacpp start
```

See [environment.md](environment.md) for model paths and mmproj requirements.

**Run the tests:**

```bash
PYTHONPATH=src .venv/bin/python -m unittest tests.integration         # all tests
PYTHONPATH=src .venv/bin/python -m unittest tests.integration.IntegrationTests.test_m_tool_listing
```

Or via the slash command (runs all tests, restarts services if needed):

```
/test-mcp
```

Expected output:

```
..........
----------------------------------------------------------------------
Ran 9 tests in 42.3s

OK
```

---

## Confirming tool use in the llama-server log

llama-server runs with `--log-verbose`, so `run/llamacpp.log` contains full
token-level detail including parsed tool calls. To verify the model actually
decided to use a tool (not just that our test called it):

```bash
grep -i "tool_call\|browser_find\|browser_read" run/llamacpp.log | tail -20
```

A successful agentic loop leaves entries like:
```
... tool_call: {"name": "browser_find", "arguments": {}}
... tool_call: {"name": "browser_read", "arguments": {"path": "identity.txt"}}
```

This is the ground truth that the model, not the test harness, initiated the
tool calls.

---

## What the tests do NOT cover

- **WebUI rendering**: inline image display requires a real browser. Verify
  manually: open `http://127.0.0.1:8080`, enable the MCP server in settings,
  ask the model to browse a directory.
- **Vision passthrough**: whether the model sees image content depends on the
  `mmproj` being loaded. The LLM vision tests confirm the model can read text
  from images, but do not verify the WebUI attachment pipeline.
- **Auth**: the integration tests disable auth (`auth_disabled=True`). Auth
  behaviour is only tested manually.
- **Path security edge cases**: `safe_resolve()` boundary conditions — add unit
  tests in `tests/test_fs.py` if edge cases matter.
