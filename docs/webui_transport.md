# WebUI Transport Investigation
date: 2026-04-12

This document records the errors encountered when connecting the llama.cpp WebUI
to the MCP server manually, the root causes found, and the unresolved question
about true e2e testing.

---

## Goal

Verify that a user can configure the MCP server in the llama.cpp WebUI settings
dialog (URL + auth header) and have it work — without running `start_llamacpp.py`
which auto-injects the config.

---

## What was tried and what happened

### Attempt 1: `/sse`, no proxy

**Settings**: `http://127.0.0.1:9090/sse`, proxy off, no auth header.

**Error in WebUI**:
```
Connection failed: Streamable HTTP error: Error POSTing to endpoint: Method Not Allowed
```

**MCP log**:
```
OPTIONS /sse HTTP/1.1  405 Method Not Allowed
POST    /sse HTTP/1.1  405 Method Not Allowed
```

**Root cause**: The browser enforces CORS for cross-origin requests (port 8080 →
port 9090). It sends an `OPTIONS` preflight which FastMCP does not handle. The
WebUI also sends `POST` (Streamable HTTP) even for an `/sse` URL — the transport
choice is determined by the client, not the URL.

---

### Attempt 2: `/sse`, proxy on, no auth header

**Settings**: `http://127.0.0.1:9090/sse`, proxy on.

**MCP log**:
```
POST /sse HTTP/1.1  405 Method Not Allowed
```

**Root cause**: The llama-server proxy always uses POST (Streamable HTTP).
The `/sse` endpoint only accepts `GET`. No `OPTIONS` this time — the proxy
bypasses browser CORS — but the transport mismatch remains.

**Key finding**: **The llama-server proxy is hardcoded to Streamable HTTP (POST).
SSE transport cannot work through it, regardless of the URL.**

---

### Attempt 3: `/mcp`, proxy on, no auth header (server still on SSE transport)

**Settings**: `http://127.0.0.1:9090/mcp`, proxy on.

**MCP log**:
```
POST /mcp HTTP/1.1  404 Not Found
```

**Root cause**: FastMCP only exposes `/mcp` when started with
`transport="streamable-http"`. Our server was running `transport="sse"`,
so `/mcp` did not exist.

---

### Attempt 4: `/mcp`, proxy on, server switched to `streamable-http`, accessed via `0.0.0.0:8080`

**Server change**: `mcp.run(transport="streamable-http")`.

**MCP log**:
```
Invalid Origin header: http://0.0.0.0:8080
POST /mcp HTTP/1.1  403 Forbidden
```

**Root cause**: FastMCP's `TransportSecurityMiddleware` (DNS-rebinding
protection) rejects requests with `Origin: http://0.0.0.0:8080`. The proxy
forwards its own origin, which is the llama-server bind address.

**Fix applied**: `transport_security=None` in the FastMCP constructor to disable
the middleware.

---

### Attempt 5: `/mcp`, proxy on, `transport_security=None`, accessed via `0.0.0.0:8080`

**MCP log**:
```
Invalid Origin header: http://0.0.0.0:8080
POST /mcp HTTP/1.1  403 Forbidden
```

Still failing — `0.0.0.0` is not a valid hostname and FastMCP still rejected it
even with `transport_security=None`. (The middleware may be enforced at multiple
layers.)

---

### Attempt 6: `/mcp`, proxy on, accessed via `127.0.0.1:8080`

**Key change**: opened `http://127.0.0.1:8080` in the browser instead of
`http://0.0.0.0:8080`.

**MCP log**:
```
POST /mcp HTTP/1.1  200 OK
Processing request of type ListToolsRequest
```

**Result**: SUCCESS. The proxy forwarded `Origin: http://127.0.0.1:8080`,
which FastMCP accepted.

---

## Current working configuration

| Setting | Value |
|---------|-------|
| llama-server URL in browser | `http://127.0.0.1:8080` |
| MCP server URL in WebUI settings | `http://127.0.0.1:9090/mcp` |
| Use llama-server proxy | **on** |
| Custom header | `Authorization: Bearer <token from mcp_token.txt>` |
| Server transport | `streamable-http` (`mcp.run(transport="streamable-http")`) |
| `transport_security` | `None` (disabled) |

---

## Test script update

`test_script/test_mcp.py` was updated from `sse_client` to `streamablehttp_client`
to match the server transport:

```python
# before
from mcp.client.sse import sse_client
async with sse_client(url, headers=headers, timeout=10) as (read, write):

# after
from mcp.client.streamable_http import streamablehttp_client
async with streamablehttp_client(url, headers=headers, timeout=10) as (read, write, _):
```

URL changed from `/sse` to `/mcp`. Test is green.

---

## The e2e testing problem (unresolved)

### What the test script actually does

The current `test_mcp.py` is **not a true e2e test**. It:

1. Connects directly to MCP server at `:9090` to fetch tool schemas
2. Manually constructs the `tools:` payload
3. POSTs to llama-server `:8080/v1/chat/completions` with tools in the request
4. Receives `finish_reason: tool_calls` from llama-server
5. Directly calls the MCP tool via Python client at `:9090`
6. POSTs round 2 back to llama-server with the tool result

**The test does the MCP client work itself.** llama-server never touches port 9090.
This validates that the model can emit structured `tool_calls` JSON and that the
MCP server responds correctly — but it does NOT validate that llama-server can
autonomously connect to and call MCP tools.

### What a true e2e test looks like

```
test script  →  POST /v1/chat/completions (no tools: field)  →  llama-server
                                                                     │
                                              llama-server connects to MCP :9090
                                              calls the tool
                                              folds result back into context
                                                                     │
test script  ←  final text response  ←──────────────────────────────┘
```

The test would only talk to `:8080`. llama-server handles the MCP loop entirely.

### Open question

**Does llama-server's `/v1/chat/completions` API support autonomous MCP tool
calling?** The MCP proxy (`--webui-mcp-proxy`) and pre-seeded config
(`--webui-config-file`) may only wire up the WebUI JavaScript — not the API
endpoint. The API endpoint may require the client to handle the tool loop
manually (as the current test does).

This needs to be investigated before claiming true e2e coverage.

### How to investigate

1. Start llama-server with `--webui-mcp-proxy --webui-config-file run/webui_config.json`
   (which pre-seeds `mcpServers` pointing to our server)
2. POST to `/v1/chat/completions` with **no** `tools:` field, just a message
   asking it to call `hello_world`
3. Observe whether the response is a final text answer or `finish_reason: tool_calls`
4. Check the MCP server log to see if llama-server made any requests to `:9090`

If llama-server makes no requests to `:9090`, the API endpoint does not support
autonomous MCP calling — only the WebUI does — and the current test structure
is the best we can do via API.

---

## Pick up here (next session)

- [ ] Investigate whether `POST /v1/chat/completions` without `tools:` triggers
      autonomous MCP calling when MCP is pre-configured in llama-server
- [ ] If yes: rewrite `test_mcp.py` to only talk to `:8080`
- [ ] If no: document the limitation and keep current test structure, but add
      a separate manual WebUI verification step to the testing guide
- [ ] Either way: update `docs/testing.md` with the confirmed architecture
