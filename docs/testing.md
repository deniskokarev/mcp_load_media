# E2E Testing Strategy
date: 2026-04-12 (updated 2026-04-12)

---

## Overview

The test loop verifies the full MCP→llama.cpp pipeline from the command line —
no browser required. A single script starts the MCP server, exercises the
browser tools through the llama-server CORS proxy, and checks results including
a model-in-the-loop identity assertion.

Workflow:

```
implement something → run test → green → commit
```

---

## Architecture

```
┌───────────────────────────────────────────────────────────────┐
│  test_script/test_mcp.py                                      │
│                                                               │
│  1. POST /cors-proxy?url=:9091/mcp  (initialize session)  ─┐ │
│  2. POST /cors-proxy?url=:9091/mcp  (tools/list)          ─┤ │
│  3. POST /cors-proxy?url=:9091/mcp  (tools/call)          ─┤ │
│  4. POST /v1/chat/completions { file content, question }   ─┤ │
└────────────────────────────────────────────────────────────┼──┘
                                                             │
              ┌──────────────────────────────────────────────┘
              ▼
   ┌─────────────────────┐
   │   llama-server      │  :8080  flags: --jinja --webui-mcp-proxy
   │   (Qwen3VL-8B)      │
   └──────┬──────────────┘
          │  /cors-proxy → TCP connection to :9091
          ▼
   ┌─────────────────────┐
   │   dkv.mcp server    │  :9091  (PYTHONPATH=src python -m dkv.mcp)
   └──────┬──────────────┘
          │  browser_find / browser_read results
          ▼ (back through llama-server proxy)
┌───────────────────────────────────────────────────────────────┐
│  test_script/test_mcp.py                                      │
│  assert tool results + model answers "Peter The Great"        │
└───────────────────────────────────────────────────────────────┘
```

All TCP connections from the test script go to `:8080`. llama-server makes the
actual connection to `:9091` via its `/cors-proxy`. This mirrors exactly what
the WebUI JavaScript does.

**Key finding**: `POST /v1/chat/completions` has **no autonomous MCP support**.
The `/cors-proxy` endpoint is the only way to route MCP traffic through
llama-server. The orchestration loop lives in the WebUI JS (and in our test).

---

## Components

| Component | Purpose |
|-----------|---------|
| `src/dkv/mcp/` | MCP server package — `browser_find` + `browser_read` tools |
| `test_script/test_mcp.py` | E2E test: all traffic via `:8080/cors-proxy` |
| `test_script/start_mcp.py` | Start/restart `python -m dkv.mcp` |
| `test_script/start_llamacpp.py` | Start llama-server with `--jinja --webui-mcp-proxy` |

---

## Quick start

**Terminal 1 — start llama-server** (do this once; leave it running):

```bash
LLAMA_MODEL=~/shared/models/Qwen3VL-8B-Instruct-Q8_0.gguf \
LLAMA_MMPROJ=~/shared/models/mmproj-Qwen3VL-8B-Instruct-F16.gguf \
test_script/start_llamacpp.py --mcp-url http://127.0.0.1:9090/mcp
```

See [environment.md](environment.md) for model compatibility and mmproj requirements.

**Terminal 2 — run the test:**

```bash
.venv/bin/python test_script/test_mcp.py
# uses port 9091, base_dir=mcp_content/
```

Expected output:

```
Checking llama-server at http://127.0.0.1:8080...
  llama-server up
Starting dkv.mcp on port 9091, base_dir=.../mcp_content...
  server up

MCP session (via http://127.0.0.1:8080/cors-proxy)...
  initialize...
  ...
  browser_find (all)...
  browser_read (hello.txt)...
  browser_read image (...)...  mimeType=image/jpeg  data_len=...
  browser_read PDF (...)...
  path traversal guard... rejected correctly
  model-in-the-loop (identity.txt)...  model answered: 'Peter The Great'

  All assertions passed.
PASS
```

> **Transport note**: The MCP server uses `transport="streamable-http"` at `/mcp`.
> The llama-server CORS proxy at `/cors-proxy?url=<target>` forwards POST requests.
> SSE transport (`GET /sse`) cannot work through it.

---

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `MCP_PORT` | `9090` | Port the MCP server listens on (start_mcp.py) |
| `MCP_BROWSER_BASE` | `$HOME` | Root directory the browser tools can access |
| `MCP_TEXT_ONLY` | *(empty)* | Set to any value to start with `--text-only` |
| `LLAMA_MODEL` | `gemma-3-12b-it-Q6_K.gguf` | Model path for start_llamacpp.py |
| `LLAMA_MMPROJ` | *(empty)* | Multimodal projector — set to enable vision |
| `LLAMA_PORT` | `8080` | llama-server port |

---

## What the test does NOT cover

- **WebUI rendering**: inline image display requires a real browser. Verify
  manually: open `http://localhost:8080`, enable the MCP server in settings,
  ask the model to browse a directory.
- **Vision passthrough**: whether the model sees image content depends on the
  mmproj being loaded (`LLAMA_MMPROJ`). Not tested automatically.
- **Path security edge cases**: `safe_resolve()` boundary conditions — add unit
  tests in `tests/test_fs.py` if edge cases matter.
