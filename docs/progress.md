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

## Next session: Phase 2

**Pick up here:**

1. [ ] Implement `config.py` — BASE_DIR from MCP_BROWSER_BASE env, MAX_IMAGE_BYTES
2. [ ] Implement `fs.py` — safe_resolve, list_dir (returns markdown table)
3. [ ] Implement `image.py` — Pillow resize + base64 encode (thumbnail + full)
4. [ ] Implement `server.py` — browser_list_dir + browser_read_file tools
5. [ ] Extend test_e2e.py (or new test_browser.py) to exercise browser tools
       using McpSession (already in test_e2e.py — reuse directly)
6. [ ] Manual WebUI test: open http://127.0.0.1:8080, verify browser tools appear
       and images render inline
