# MCP Server Authentication

## How the agentic loop works

The llama.cpp WebUI JavaScript is the MCP client — not llama-server. The browser
orchestrates the full tool-calling cycle:

```
  Browser                  llama-server (:8080)          MCP server (:9090)
     │                            │                              │
     │── 1. tools/list ──────────────────────────────────────►  │
     │◄─────────────────────────────────── tool schemas ────────│
     │                            │                              │
     │── 2. POST /v1/chat/completions ──►  │                    │
     │       { tools: [...], messages }    │  (model runs)      │
     │◄── 3. finish_reason: tool_calls ───│                    │
     │       { name, arguments }          │                      │
     │                            │                              │
     │── 4. tools/call ──────────────────────────────────────►  │
     │◄─────────────────────────────────── tool result ─────────│
     │                            │                              │
     │── 5. POST /v1/chat/completions ──►  │                    │
     │       { tool result }              │  (model runs)       │
     │◄── 6. final text response ─────────│                    │
```

Steps 1 and 4 (browser ↔ MCP server) are the only place auth matters for
the MCP connection. The model drives steps 2–6 but never talks to the MCP
server directly.

## Why the proxy is used

Steps 1 and 4 are cross-origin requests: the page is served from
`http://127.0.0.1:8080` but the MCP server is at `http://127.0.0.1:9090`.
Different port = different origin. Browsers block such requests unless the
target responds to a CORS preflight (`OPTIONS`) with
`Access-Control-Allow-Origin` headers — which FastMCP does not emit.

The llama-server CORS proxy (`--webui-mcp-proxy`) sidesteps this: the browser
sends steps 1 and 4 to `http://127.0.0.1:8080/cors-proxy?url=:9090/mcp` and
llama-server makes the outbound TCP connection to `:9090`. Same origin from
the browser's perspective; no preflight needed.

The alternative — adding `CORSMiddleware` to the FastMCP app — would work but
is the wrong trade-off for a local tool server: it would allow any page the
user visits to call filesystem tools if it can guess or obtain the bearer token.
Routing through the proxy keeps the MCP server reachable only from localhost
processes, not from arbitrary browser origins.

---

Static bearer-token auth for the MCP endpoint. Auth is **on by default**.

## How it works

- On first start, `mcp_server_main.py` generates a random UUID and writes it to
  `mcp_token.txt` (gitignored) if the file doesn't exist.
- Every request to `/mcp` must carry `Authorization: Bearer <token>`
  or the server returns 401.
- `test_script/start_llamacpp.py` reads `mcp_token.txt` and injects the token into
  `run/webui_config.json` as a `headers` field so the llama.cpp WebUI forwards it
  automatically.

## CLI interface (`mcp_server_main.py`)

```
usage: mcp_server_main.py [--port PORT] [--log FILE] [--token-file FILE]
                           [--DANGER-disable-auth]

  --port PORT          listen port (default: 9090)
  --log FILE           Append structured logs to FILE (default: stderr only)
  --token-file FILE    File containing the bearer token (default: mcp_token.txt)
  --DANGER-disable-auth  Start without auth — any caller can invoke tools
```

## `test_script/start_mcp.py`

```
test_script/start_mcp.py [hello|browser] [--DANGER-disable-auth]
```

Passes `--port`, `--log`, `--token-file` to the server. Any extra flags
(e.g. `--DANGER-disable-auth`) are forwarded verbatim.

## Disabling auth

```bash
test_script/start_mcp.py hello --DANGER-disable-auth
# or directly:
.venv/bin/python mcp_server_main.py --DANGER-disable-auth
```

The server logs a prominent warning and accepts unauthenticated connections.

## Implementation

| File | Role |
|------|------|
| `mcp_server_main.py` | `StaticTokenVerifier` implements `mcp.server.auth.provider.TokenVerifier`; wired into FastMCP via `token_verifier=` + `auth=AuthSettings(...)`; generates token file if absent |
| `test_script/start_mcp.py` | Passes `--port/--log/--token-file` CLI args; forwards extra flags |
| `test_script/start_llamacpp.py` | Reads `mcp_token.txt` and writes `headers: {"Authorization": "Bearer …"}` into `run/webui_config.json` |
| `test_script/test_mcp.py` | Reads `mcp_token.txt` and passes `Authorization` header through the CORS proxy |

## Key findings

- FastMCP uses `BearerAuthBackend` + Starlette's `AuthenticationMiddleware`
  when a `TokenVerifier` is provided.
- `AuthSettings` requires both `issuer_url` and `resource_server_url`
  (`Field(...)` — required despite the `| None` type hint).
- `AccessToken` requires a `token` field (the raw token string) in addition to
  `client_id` and `scopes`.
- The llama.cpp WebUI `headers` field in `mcpServers` is a JSON-stringified
  `Record<string, string>` parsed by the store before being forwarded through
  the CORS proxy to the MCP server.
