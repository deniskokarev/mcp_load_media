# llama.cpp Interface Notes

Reference for how the llama.cpp WebUI and llama-server interact with the MCP
server — agentic loop mechanics, image rendering pipeline, UI limitations, and
transport configuration.

---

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

Steps 1 and 4 are the only place where the MCP connection is used. The model
drives steps 2–6 but never talks to the MCP server directly.

**`POST /v1/chat/completions` has no autonomous MCP support.** The CORS proxy
(`--webui-mcp-proxy`) and pre-seeded config (`--webui-config-file`) wire up the
WebUI JavaScript only. The API endpoint requires the client to run the tool loop
manually — which is exactly what the WebUI JS and `test_mcp.py` both do.

---

## Why the CORS proxy is used

Steps 1 and 4 are cross-origin requests: the page is served from
`http://127.0.0.1:8080` but the MCP server is at `http://127.0.0.1:9090`.
Different port = different origin. Browsers block such requests unless the
target responds to a CORS preflight (`OPTIONS`) — which FastMCP does not emit.

The llama-server CORS proxy (`--webui-mcp-proxy`) sidesteps this: the browser
sends steps 1 and 4 to `http://127.0.0.1:8080/cors-proxy?url=:9090/mcp` and
llama-server makes the outbound TCP connection to `:9090`. Same origin from
the browser's perspective; no preflight needed.

The alternative — adding `CORSMiddleware` — would allow any page the user visits
to call filesystem tools. Routing through the proxy keeps the MCP server
reachable only from localhost processes.

---

## Image rendering pipeline

The WebUI has a complete image display path for MCP tool results. No UI
modification is needed.

### Step 1 — MCP Protocol Layer (`mcp.service.ts:535-558`)

`MCPService.formatSingleContent()` handles MCP spec content types:

```ts
// content.type === "image"  →  raw base64 in content.data
if (content.type === MCPContentType.IMAGE && content.data) {
    return createBase64DataUrl(content.mimeType ?? DEFAULT_IMAGE_MIME_TYPE, content.data);
    // produces: "data:image/png;base64,..."
}
```

An MCP tool returning `{ type: "image", data: "<base64>", mimeType: "image/png" }`
is converted to a data URI string before the agentic store ever sees it.

### Step 2 — Agentic Store (`agentic.svelte.ts:624-651`)

The data URI line hits `extractAttachmentsFromResult()`, which detects
`/^data:([^;]+);base64,...$/` and promotes image data URIs to structured
`DatabaseMessageExtraImageFile` attachments, replacing the raw line with
`[Attachment saved: mcp-attachment-<ts>.png]`.

### Step 3 — Rendering (`ChatMessageAgenticContent.svelte:204-217`)

`parseToolResultWithImages()` maps each `[Attachment saved: ...]` line back to
its `DatabaseMessageExtraImageFile` and renders `<img src={base64Url}>` inline.

---

## What the MCP tool must return

**Preferred (proper MCP spec)** — return a content block with `type: "image"`:

```json
{
  "content": [
    { "type": "image", "data": "<base64-bytes>", "mimeType": "image/png" }
  ]
}
```

**Also works (fallback)** — return a bare data URI string in a `text` block:

```
data:image/png;base64,<base64-encoded-bytes>
```

Detection regex (from `tools/server/webui/src/lib/constants/mcp-resource.ts:19`):

```ts
/^data:([^;]+);base64,([A-Za-z0-9+/]+=*)$/
```

The line must match this regex after trimming whitespace.

Anything with MIME prefix `image/` works. Common: `image/png`, `image/jpeg`,
`image/gif`, `image/webp`.

---

## Interactive UI limitations

**Elicitation**: MCP spec (2025-03-26+) defines server-initiated structured user
input. The llama.cpp WebUI declares only `capabilities: { tools: { listChanged: true } }` —
no `elicitation`. Elicitation requests from the server are silently rejected.

**HTML injection**: `remarkLiteralHtml` converts all raw HTML to escaped text
before rendering. `<button>`, `<select>`, `<input>` appear as literal characters.

**Markdown tables**: render correctly (GFM + CSS). Links in cells work and get
`target="_blank"`. No way to make a table row trigger a tool call.

**Practical file selection patterns (no llama.cpp changes needed)**:

| Pattern | How it works |
|---|---|
| User types filename | Return directory listing as table; user types filename; LLM calls tool |
| Numbered list | Return `1. photo.jpg  2. report.pdf`; user replies "2"; LLM maps to filename |
| Clickable links | Links open in new tab — not useful for looping back into tool calls |

---

## Caveats

- **File size**: large images produce very long base64 strings. Resize
  server-side (PIL / Pillow) before encoding, or cap at ~5 MB.
- **Security**: restrict the browsable root — never expose `/` or paths outside
  the configured base dir. Path traversal (`../`) must be blocked.
- **Non-image files**: PDF is extracted as text; audio and other formats do not
  trigger inline rendering via the data URI path (only `image/*` MIME prefix).
- **Markdown images won't work**: `![alt](path)` in tool result text is NOT
  resolved to a local file — only the data URI mechanism works.
- **Model vision**: the image is also passed to the model as a vision content
  part (`agentic.svelte.ts:549-552`) — only if the active model supports vision.
  Display works regardless.

---

## Key source files

| Purpose | File |
|---------|------|
| Data URI detection + attachment extraction | `tools/server/webui/src/lib/stores/agentic.svelte.ts:624-658` |
| Attachment name / regex constants | `tools/server/webui/src/lib/constants/mcp-resource.ts` |
| Tool result → image line parser | `tools/server/webui/src/lib/utils/agentic.ts:173-190` |
| Inline image rendering in tool results | `tools/server/webui/src/lib/components/app/chat/ChatMessages/ChatMessageAgenticContent.svelte:204-217` |
| ATTACHMENT_SAVED_REGEX | `tools/server/webui/src/lib/constants/agentic.ts:3` |
| Image attachment type definition | `tools/server/webui/src/lib/types/database.d.ts:25-29` |
| Rehype plugin resolving attachment `<img>` src | `tools/server/webui/src/lib/markdown/resolve-attachment-images.ts` |

---

## Transport: obstacles and final configuration

Getting the WebUI to talk to the MCP server required working through several
layers. Key failures encountered:

1. **No proxy, `/sse` URL** — browser CORS preflight (`OPTIONS`) hits FastMCP,
   which returns 405. Cross-origin blocked before any MCP traffic flows.

2. **Proxy on, `/sse` URL** — proxy bypasses CORS but sends `POST` (Streamable
   HTTP). The `/sse` endpoint only accepts `GET`. Transport mismatch; 405.
   **The llama-server proxy is hardcoded to Streamable HTTP (POST) — SSE
   transport cannot work through it regardless of URL.**

3. **Proxy on, `/mcp` URL, server on SSE transport** — `/mcp` endpoint doesn't
   exist in SSE mode. 404. Must use `transport="streamable-http"`.

4. **Proxy on, `streamable-http`, accessed via `0.0.0.0:8080`** — FastMCP's
   DNS-rebinding protection (`TransportSecurityMiddleware`) rejects
   `Origin: http://0.0.0.0:8080`. Fix: `transport_security=None` in the FastMCP
   constructor. Even with that, `0.0.0.0` as the hostname remains rejected.

5. **Accessed via `127.0.0.1:8080`** — success. The proxy forwards
   `Origin: http://127.0.0.1:8080`, which FastMCP accepts.

### Working configuration

| Setting | Value |
|---------|-------|
| Browser URL for llama-server | `http://127.0.0.1:8080` |
| MCP URL in WebUI settings | `http://127.0.0.1:9090/mcp` |
| Use llama-server proxy | **on** |
| Custom header | `Authorization: Bearer <token from mcp_token.txt>` |
| Server transport | `streamable-http` (`mcp.run(transport="streamable-http")`) |
| `transport_security` | `None` (disabled) |
