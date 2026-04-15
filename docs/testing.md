# E2E Testing Strategy
date: 2026-04-12

---

## Overview

The test loop lets you verify the full MCP→llama.cpp pipeline from the command
line — no browser required. A single script starts the MCP server, drives the
model through a tool call, and checks the result.

Once the baseline is green, the workflow is:

```
implement something → run test → green → commit
```

---

## Architecture

### True E2E (`test_e2e.py`) — preferred

```
┌───────────────────────────────────────────────────────────────┐
│  test_e2e.py                                                  │
│                                                               │
│  1. POST /cors-proxy?url=:9090/mcp  (initialize session)  ─┐ │
│  2. POST /cors-proxy?url=:9090/mcp  (tools/list)          ─┤ │
│  3. POST /v1/chat/completions { tools, messages }          ─┤ │
└────────────────────────────────────────────────────────────┼──┘
                                                             │
              ┌──────────────────────────────────────────────┘
              ▼
   ┌─────────────────────┐
   │   llama-server      │  :8080  flags: --jinja --webui-mcp-proxy
   │   (Qwen3-4b)        │
   └──────┬──────────────┘
          │  /cors-proxy → proxies request to :9090
          │  TCP connection from llama-server to MCP server
          ▼
   ┌─────────────────────┐
   │   MCP server        │  :9090  (mcp_server_main.py)
   └──────┬──────────────┘
          │  tool result
          ▼ (back through llama-server proxy)
┌───────────────────────────────────────────────────────────────┐
│  test_e2e.py                                                  │
│                                                               │
│  4. POST /cors-proxy?url=:9090/mcp  (tools/call)           ─┐ │
│  5. POST /v1/chat/completions { tool result }              ─┘ │
│  6. assert final response + MCP log entry                     │
└───────────────────────────────────────────────────────────────┘
```

All TCP connections from the test script go to `:8080`. llama-server makes
the actual connection to `:9090` via its `/cors-proxy` CORS proxy. This mirrors
exactly what the WebUI JavaScript does.

**Key finding**: `POST /v1/chat/completions` has **no autonomous MCP support**.
The `/cors-proxy` endpoint is the only way to route MCP traffic through
llama-server. There is no API-level MCP agent loop built into llama-server;
that logic lives entirely in the WebUI JS (and in our test script).

### Legacy test (`test_mcp.py`)

The original test directly connects to `:9090` for MCP operations. It's kept
for reference but `test_e2e.py` is the preferred test going forward.

```
┌─────────────────────────────────────────────────────────────┐
│  test_mcp.py                                                │
│  Connects directly to :9090 for MCP — NOT true e2e         │
└─────────────────────────────────────────────────────────────┘
```

---

## Components

| Component | Purpose |
|-----------|---------|
| `mcp_server_main.py` | Minimal MCP server — single `hello_world` tool. Baseline smoke test. |
| `server.py` (Phase 2) | Real MCP server — `browser_list_dir` + `browser_read_file` tools. |
| `test_script/test_e2e.py` | **True E2E test**: all traffic via `:8080/cors-proxy`. No direct `:9090` connection. |
| `test_script/test_mcp.py` | Legacy test: connects to `:9090` directly. Kept for reference. |
| `test_script/start_llamacpp.py` | Starts llama-server with `--jinja --webui-mcp-proxy` and pre-seeded WebUI config. |
| `test_script/probe_e2e.py` | Investigation script: confirmed API has no autonomous MCP support. |

---

## Quick start

**Terminal 1 — start llama-server** (do this once; leave it running):

```bash
LLAMA_MODEL=~/shared/models/Qwen_3_4b-Q8_0.gguf test_script/start_llamacpp.py
```

See [environment.md](environment.md) for model compatibility and mmproj requirements.

**Terminal 2 — run the test:**

```bash
# True e2e — preferred: all MCP traffic routed through :8080/cors-proxy
.venv/bin/python test_script/test_e2e.py

# Legacy: test script connects directly to :9090
.venv/bin/python test_script/test_mcp.py
```

Expected output for `test_e2e.py`:

```
Checking llama-server at http://127.0.0.1:8080...
  llama-server is up
  /cors-proxy endpoint: available
Checking MCP server at http://127.0.0.1:9090/mcp...
  MCP server already running
MCP session (all traffic via :8080/cors-proxy)...
  initialize...
  protocolVersion=2024-11-05  session=<uuid>
  list_tools...
  tools: ['hello_world']
  POST /v1/chat/completions (round 1)...
  finish_reason: 'tool_calls'
  calling hello_world({}) via proxy...
  tool result: 'hello from mcp'
  POST /v1/chat/completions (round 2)...
  final response: '...'
  log entry confirmed
PASS
```

Both tests manage the MCP server lifecycle automatically if not already running.
llama-server stays running between test runs for fast iteration.

> **Transport note**: The MCP server uses `transport="streamable-http"` (FastMCP)
> and listens at `/mcp`. The llama-server CORS proxy at `/cors-proxy?url=<target>`
> forwards POST requests — SSE transport cannot work through it.

---

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `LLAMA_URL` | `http://127.0.0.1:8080` | llama-server base URL |
| `MCP_PORT` | `9090` | Port the MCP server listens on |
| `LLAMA_MODEL` | `gemma-3-12b-it-Q6_K.gguf` | Model path for start_llamacpp.py |
| `LLAMA_MMPROJ` | *(empty)* | Multimodal projector — set to enable vision |
| `LLAMA_PORT` | `8080` | llama-server port |
| `MCP_BROWSER_BASE` | `$HOME` | Root directory the browser tools can access |

---

## Extending the tests

For Phase 2, extend `test_mcp.py` or add `test_script/test_browser.py`:

```python
# Point at server.py instead of mcp_server_main.py
# Use McpSession (from test_mcp.py) to call browser_list_dir(".")
#   → assert returns a markdown table
# Use McpSession to call browser_read_file("some_image.jpg")
#   → assert returns base64 data URI
# All MCP calls go through :8080/cors-proxy
```

`McpSession` in `test_mcp.py` is the reusable building block — import it and swap
tool names and assertions.

---

## What the test does NOT cover

- **WebUI rendering**: inline image display requires a real browser. Verify
  manually: open `http://localhost:8080`, enable the MCP server in settings,
  ask the model to browse a directory.
- **Vision passthrough**: whether the model can "see" the image content depends
  on the mmproj being loaded (`LLAMA_MMPROJ`). Not tested automatically.
- **Path security**: `safe_resolve()` boundary cases — add unit tests in
  `tests/test_fs.py` if edge cases matter.
