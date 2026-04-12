# MCP Browser Plugin — Research Notes
date: 2026-04-11
status: research / pre-implementation

## Goal

Build an MCP plugin that browses the local filesystem. When a file is an image,
display it inline in the llama.cpp WebUI chat console — not just a path string.

---

## MCP Bridge — Does It Already Support Image Results?

**Yes, completely. No llama.cpp changes needed.**

The full pipeline from MCP protocol → inline image display works out of the box.
Here is the complete chain:

### Step 1 — MCP Protocol Layer (`mcp.service.ts:535-558`)

`MCPService.formatSingleContent()` handles the MCP spec content types:

```ts
// content.type === "image"  →  raw base64 in content.data
if (content.type === MCPContentType.IMAGE && content.data) {
    return createBase64DataUrl(content.mimeType ?? DEFAULT_IMAGE_MIME_TYPE, content.data);
    // produces: "data:image/png;base64,..."
}
```

So an MCP tool that returns a proper `{ type: "image", data: "<base64>", mimeType: "image/png" }`
content block is **already converted to a data URI string** by the service layer.

### Step 2 — Agentic Store (`agentic.svelte.ts:624-651`)

The data URI line hits `extractAttachmentsFromResult()`, which detects
`/^data:([^;]+);base64,...$/` and promotes image data URIs to structured
`DatabaseMessageExtraImageFile` attachments, replacing the raw line with
`[Attachment saved: mcp-attachment-<ts>.png]`.

### Step 3 — Rendering (`ChatMessageAgenticContent.svelte:204-217`)

`parseToolResultWithImages()` maps each `[Attachment saved: ...]` line back to
its `DatabaseMessageExtraImageFile` and renders `<img src={base64Url}>` inline.

---

## How llama.cpp WebUI Renders Images from Tool Results

The WebUI (SvelteKit 5, remark+rehype pipeline) already has a complete image
display path for MCP tool results. No UI modification is needed.

### The Contract: What Your MCP Tool Must Return

**Preferred (proper MCP spec)**: return a content block with `type: "image"`:

```json
{
  "content": [
    { "type": "image", "data": "<base64-bytes>", "mimeType": "image/png" }
  ]
}
```

The MCP service layer (`mcp.service.ts:540-542`) converts this to a data URI
automatically before the agentic store ever sees it.

**Also works (fallback)**: return a bare data URI string in a `text` content block:

```
data:image/png;base64,<base64-encoded-bytes>
```

Detection regex (from `tools/server/webui/src/lib/constants/mcp-resource.ts:19`):

```ts
/^data:([^;]+);base64,([A-Za-z0-9+/]+=*)$/
```

The line must match this regex **after trimming whitespace**.

### What Happens Next (Automatic, in the WebUI)

1. `agentic.svelte.ts:624-651` — after every tool call, each line of the result
   is scanned for the data URI regex.
2. If a match is found and the MIME type starts with `image/`:
   - The data URI line is replaced with `[Attachment saved: mcp-attachment-<ts>-<n>.png]`
   - An `DatabaseMessageExtraImageFile` object is pushed to the message's `extras` array
3. `agentic.ts:173-190` — `parseToolResultWithImages()` re-maps the saved
   attachment lines back to `{ text, image }` pairs for rendering.
4. `ChatMessageAgenticContent.svelte:204-217` — renders each line; if a line has
   an `image`, an `<img src={line.image.base64Url}>` is inserted inline.

### Supported Image MIME Types

Anything with MIME prefix `image/` works. The extension mapping lives in
`mcp-resource.ts`. Common: `image/png`, `image/jpeg`, `image/gif`, `image/webp`.

---

## Implementation Plan for the MCP Browser Tool

### MCP Tool: `browser_read_file`

**Input**: `path: string`

**Logic**:
```python
import base64, mimetypes, pathlib

def browser_read_file(path: str) -> str:
    p = pathlib.Path(path).expanduser().resolve()
    mime, _ = mimetypes.guess_type(str(p))
    if mime and mime.startswith("image/"):
        data = base64.b64encode(p.read_bytes()).decode()
        return f"data:{mime};base64,{data}"
    else:
        return p.read_text(errors="replace")
```

**Return value**: a single line with the data URI — the WebUI renders it as an
inline image automatically.

### MCP Tool: `browser_list_dir`

**Input**: `path: string`

**Returns**: directory listing with file names, sizes, and MIME type hints.
Mark image files clearly so the LLM knows to call `browser_read_file` on them.

---

## Key Source Files (for reference)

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

## Caveats

- **File size**: large images will produce very long base64 strings. Consider
  resizing server-side before encoding (PIL / Pillow), or cap at ~5 MB.
- **Security**: restrict the browsable root — never expose `/` or paths outside
  a configured base dir. Path traversal (`../`) must be blocked.
- **Non-image files**: return text as-is. PDF, audio, etc. do not currently
  trigger inline rendering via the data URI path (only `image/*` MIME prefix).
- **Markdown images won't work**: `![alt](path)` in tool result text is NOT
  resolved to a local file. Only the data URI line mechanism works.
- **Model vision**: the image is also passed back to the model as a vision
  content part (`agentic.svelte.ts:549-552`) — only if the active model
  supports vision. The display still works regardless.

---

---

## Interactive UI — What's Possible

### MCP spec: elicitation exists but llama.cpp doesn't implement it

The MCP spec (2025-03-26+) defines **elicitation**: a server-initiated request
for structured user input (text, yes/no, select from choices). The llama.cpp
WebUI MCP client declares only:

```ts
// constants/mcp.ts:28
capabilities: { tools: { listChanged: true } }
// no "sampling", no "elicitation"
```

So `elicitation` requests from your server will be silently ignored / rejected.

### WebUI HTML rendering: deliberately stripped

`remarkLiteralHtml` (markdown/literal-html.ts) converts **all raw HTML to
escaped text** before rendering. You cannot inject `<button>`, `<select>`, or
`<input>` elements through tool result text — they appear as literal characters.

### Markdown tables: static only

GFM tables render correctly with full CSS styling. Links inside cells work and
get `target="_blank"` via `rehypeEnhanceLinks`. But there is no way to make a
table row trigger a tool call — it's pure static HTML.

### Practical options for file selection today (no llama.cpp changes)

| Pattern | How it works |
|---|---|
| **User types filename** | Return directory listing as table; user types "open photo.jpg"; LLM calls tool |
| **Numbered list** | Return `1. photo.jpg  2. report.pdf`; user replies "2"; LLM maps to filename |
| **Clickable links (open only)** | Links in table cells open in new tab — not useful for loopback into tool calls |
| **Elicitation + UI patch** | Requires implementing MCP elicitation in the WebUI (significant llama.cpp contribution) |

**Recommended for this project**: numbered list. Zero friction, works today.

---

## Next Steps

- [ ] Scaffold MCP server (Python `mcp` SDK or TypeScript `@modelcontextprotocol/sdk`)
- [ ] Implement `browser_list_dir` and `browser_read_file` tools
- [ ] Add configurable base-directory restriction
- [ ] Test with llama.cpp WebUI (connect via MCP settings)
- [ ] Optional: server-side image resize before base64 encoding
