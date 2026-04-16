# mcp_browser

An MCP server that lets an LLM search and load files from a local folder on demand. The model can find text documents, PDFs, and images by name or filter, then load their contents directly into the conversation context — including images rendered inline. Designed for use with [llama.cpp](https://github.com/ggerganov/llama.cpp) but works with any MCP-compatible client.

Exposes two tools over Streamable HTTP with bearer-token authentication:
- **`browser_find`** — search a directory by type, name pattern, age, or size
- **`browser_read`** — load a file into context (text, PDF, or image)

---

## How it works

```
Browser / test_mcp.py
    │
    ├── POST :8080/cors-proxy?url=:9090/mcp   tools/list, tools/call
    │         (llama-server proxies to MCP)
    │
    └── POST :8080/v1/chat/completions         model inference
```

1. `mcp_server_main.py` exposes tools over Streamable HTTP (FastMCP, port 9090).
2. `test_script/start_llamacpp.py` starts llama-server with `--webui-mcp-proxy` and pre-seeds the MCP server URL + bearer token into the WebUI config so the browser picks them up automatically.
3. `test_script/test_mcp.py` drives the full agentic loop without a browser: all MCP calls go through the llama-server CORS proxy, model inference via `/v1/chat/completions`.

See [docs/auth.md](docs/auth.md) for the full 6-step cycle diagram.

---

## Quick start

### 1. Install dependencies

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 2. Edit `env.yaml`

Set `server.exe`, `models.dir`, and `models.chat_tools` for your machine. The recommended tool-calling model is `Qwen_3_4b-Q8_0.gguf`.

### 3. Start llama-server

```bash
llama-server \
  --ctx-size $((128*1024)) \
  -m ~/shared/models/Qwen3VL-8B-Instruct-Q8_0.gguf \
  --mmproj ~/shared/models/mmproj-Qwen3VL-8B-Instruct-F16.gguf \
  --jinja --webui-mcp-proxy \
  --host 0.0.0.0 --port 8080
```

Starts llama-server with `--jinja --webui-mcp-proxy --webui-config-file`, writing the MCP token into `run/webui_config.json`.

> **`--webui-mcp-proxy` is required.** It enables the `/cors-proxy` endpoint
> that the WebUI uses to forward MCP requests. Without it the browser cannot
> reach the MCP server (cross-origin request blocked by the browser's CORS
> policy) and the test script's proxy-based transport also fails.

### 4. Start the MCP server

```bash
test_script/start_mcp.py hello
```

Starts `mcp_server_main.py` on port 9090 (from `env.yaml`). A bearer token is auto-generated in `mcp_token.txt` on first run.

### 5. Run the test

```bash
.venv/bin/python test_script/test_mcp.py
```

Expected output:

```
Checking llama-server at http://127.0.0.1:8080...
  llama-server is up
Starting mcp_server_main.py on port 9090...
  MCP server up
  connecting to MCP server...
  MCP tools: ['hello_world']
  POST /v1/chat/completions (round 1)...
  finish_reason: tool_calls
  calling MCP tool hello_world({})...
  tool result: 'hello from mcp'
  POST /v1/chat/completions (round 2)...
  final response: '...'
  checking run/mcp.log for tool_call entry...
  log entry confirmed
PASS
```

---

## Connecting the WebUI to the MCP server

`start_llamacpp.py` pre-seeds the MCP server URL and token into the WebUI via
`--webui-config-file`, so the connection is already configured when you open the
browser. To configure it manually (or to verify the settings):

1. Open `http://127.0.0.1:8080` in a browser.
2. Open **Settings → MCP**.
3. Click **+ Add New Server** (or edit the existing entry).
4. Set **Server URL** to `http://127.0.0.1:9090/mcp`.
5. Enable **Use llama-server proxy** — routes MCP traffic through
   `llama-server /cors-proxy` instead of the browser connecting directly to
   `:9090`. Required for any MCP server on a different port: without it the
   browser sends a CORS preflight (`OPTIONS`) that FastMCP rejects with 401,
   and the connection fails before a single tool is listed. Proxy-off only
   works for MCP servers that explicitly support CORS (e.g. a cloud-hosted
   service returning `Access-Control-Allow-Origin` headers).
6. Under **Custom Headers**, add:
   - Key: `Authorization`
   - Value: `Bearer <contents of mcp_token.txt>`
7. Click **Update**, then **Save settings**.

![MCP settings dialog](docs/settings_mcp.png)

The server will connect and list available tools. Once connected, mention a tool
by name in the chat or ask the model to use it — the agentic loop runs entirely
inside the WebUI.

See [docs/auth.md](docs/auth.md) for a diagram of the full 6-step browser ↔
llama-server ↔ MCP cycle and an explanation of why the proxy is required.

---

## Authentication

Auth is **on by default**. On first start the server generates a UUID token and writes it to `mcp_token.txt` (gitignored). Every request to `/mcp` must present:

```
Authorization: Bearer <token>
```

`test_script/llamacpp.py` reads `mcp_token.txt` and injects the `Authorization` header into `run/webui_config.json` so the WebUI forwards it automatically. `test_script/test_mcp.py` does the same when running the agentic loop.

---

## Model compatibility

llama-server must be started with `--jinja` for structured tool calls to work.

| Model | Tool calling | Notes |
|---|---|---|
| `Qwen_3_4b-Q8_0.gguf` | ✅ | Recommended — loads in ~6 s, fast iteration |
| `Qwen2.5-32B-Instruct-*` | ✅ | Best quality, slower |
| `gemma-3-12b-it-Q6_K.gguf` | ❌ | Narrates calls in text, no `tool_calls` JSON |
| `Mistral-Small-3.2-24B-*` | untested | Likely works |

---

## Claude Code skills

If you open this project in [Claude Code](https://claude.ai/code), three slash commands are available:

### `/start-llamacpp [model]`

Start or restart llama-server with a fuzzy model name match.

```
/start-llamacpp Qwen_3_4b       # starts with Qwen_3_4b-Q8_0.gguf
/start-llamacpp Mistral-Small   # starts with Mistral-Small-3.2-24B-Instruct-...
```

Handles mmproj detection (skips it when no projector matches), PID management, and log routing to `run/`.

### `/start-mcp [hello|browser]`

Start or restart the MCP server.

```
/start-mcp              # hello mode (default) — mcp_server_main.py
/start-mcp hello        # same
/start-mcp browser      # Phase 2 server.py with MCP_BROWSER_BASE set
```

Kills any existing instance, starts fresh, polls `/mcp` for readiness, and reports the PID, port, and auth status.

### `/test-mcp`

Run the full end-to-end test. Checks whether llama-server and the MCP server are running, restarts whichever is needed, runs `test_mcp.py`, and reports the three assertions:

- `finish_reason: tool_calls` — model issued a structured call
- `tool result: 'hello from mcp'` — MCP server was actually invoked
- log entry confirmed — structured entry written to `run/mcp.log`

```
/test-mcp
```

---

## Project layout

```
mcp_server_main.py          # MCP server — hello_world tool (Phase 0)
test_script/
  start_llamacpp.py         # start llama-server, inject WebUI config
  start_mcp.py              # start MCP server, write PID
  test_mcp.py               # end-to-end agentic loop test
env.yaml                    # machine-specific paths and ports
run/                        # PID files, logs, generated WebUI config (gitignored)
docs/
  research.md               # protocol internals, rendering pipeline
  implementation.md         # architecture and build order
  environment.md            # model paths and compatibility table
  testing.md                # test architecture and what is not covered
  auth.md                   # auth design and implementation notes
  progress.md               # session-by-session progress log
```

---

## What's next (Phase 2)

- `config.py` — `BASE_DIR` from `MCP_BROWSER_BASE` env, `MAX_IMAGE_BYTES`
- `fs.py` — `safe_resolve`, `list_dir` returning a GFM markdown table with inline thumbnails
- `image.py` — Pillow resize + base64 encode
- `server.py` — `browser_list_dir` and `browser_read_file` tools
- Extended test loop exercising both browser tools
- Manual WebUI verification: images render inline in the llama.cpp chat interface
