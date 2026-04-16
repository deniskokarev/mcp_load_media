# FastMCP ResourceWarning: Unclosed MemoryObjectReceiveStream

**Package:** `mcp` 1.27.0  
**Affected class:** `mcp.server.streamable_http.StreamableHTTPServerTransport`  
**Root cause:** `_handle_post_request` SSE path creates `sse_stream_reader` but never closes it  
**Workaround:** `FastMCP(..., json_response=True)`

---

## Symptoms

When running a FastMCP server with default settings (`json_response=False`) and
making any POST request (initialize, tools/call, etc.), Python's GC emits:

```
ResourceWarning: Unclosed <MemoryObjectReceiveStream at 0x...>
  anyio/streams/memory.py:189, in __del__
```

One warning fires per POST request. With sessions that make many calls the
output becomes extremely noisy, masking real resource leaks.

## Root Cause

`_handle_post_request` in `streamable_http.py` branches on
`self.is_json_response_enabled`:

```python
if self.is_json_response_enabled:        # JSON path — no leak
    ...
    finally:
        await self._clean_up_memory_streams(request_id)
else:                                    # SSE path — leaks sse_stream_reader
    sse_stream_writer, sse_stream_reader = anyio.create_memory_object_stream(0)
    ...
    response = EventSourceResponse(content=sse_stream_reader, ...)
    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(response, scope, receive, send)
            ...
    except Exception:
        await sse_stream_writer.aclose()
        await sse_stream_reader.aclose()   # only closed on exception
        ...
    # ↑ sse_stream_reader is NOT closed on the happy path
```

`sse_stream_reader` is a local variable passed to `EventSourceResponse` as
`content`. `EventSourceResponse` iterates it but does not call `aclose()` when
iteration completes normally. The variable goes out of scope at the end of the
request handler without `_closed` being set, so `__del__` fires the warning.

`is_json_response_enabled` defaults to `False` because
`StreamableHTTPSessionManager(json_response=False)` is the default, propagated
from `FastMCP(json_response=False)`.

## Minimal Reproducer

```python
import gc, threading, time, httpx, uvicorn
from mcp.server.fastmcp import FastMCP

PORT = 19191

mcp = FastMCP("repro", host="127.0.0.1", port=PORT, transport_security=None)
# json_response defaults to False — SSE path active

@mcp.tool()
def ping() -> str:
    return "pong"

app = mcp.streamable_http_app()
srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="error"))
t   = threading.Thread(target=srv.run, daemon=True)
t.start()
time.sleep(1.0)

r = httpx.post(
    f"http://127.0.0.1:{PORT}/mcp",
    json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    },
    headers={
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    },
    timeout=5,
)
sid = r.headers["mcp-session-id"]

httpx.post(
    f"http://127.0.0.1:{PORT}/mcp",
    json={
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "ping", "arguments": {}},
    },
    headers={
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Mcp-Session-Id": sid,
    },
    timeout=5,
)

httpx.delete(f"http://127.0.0.1:{PORT}/mcp",
             headers={"Mcp-Session-Id": sid}, timeout=5)

srv.should_exit = True
t.join(timeout=5)
gc.collect()
# Prints 2x: ResourceWarning: Unclosed <MemoryObjectReceiveStream at 0x...>
```

Run with `python -W error::ResourceWarning repro.py` — two `ResourceWarning`s
are printed by `__del__` (they appear as "Exception ignored in" because `__del__`
cannot raise).

## Workaround

Pass `json_response=True` to `FastMCP`. This routes all POST requests through
the JSON response path, which properly cleans up all memory streams:

```python
mcp = FastMCP("repro", host="127.0.0.1", port=PORT,
              transport_security=None, json_response=True)  # ← fix
```

With this change `gc.collect()` after shutdown produces zero `ResourceWarning`s.

## Fix Location

The SSE path in `_handle_post_request` (around line 584 in
`mcp/server/streamable_http.py`) should close `sse_stream_reader` in a
`finally` block, mirroring the JSON path:

```python
else:
    sse_stream_writer, sse_stream_reader = anyio.create_memory_object_stream(0)
    ...
    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(response, scope, receive, send)
            ...
    except Exception:
        await sse_stream_writer.aclose()
        await sse_stream_reader.aclose()
        await self._clean_up_memory_streams(request_id)
+   finally:
+       await sse_stream_reader.aclose()   # ensure closed on happy path too
```

## Versions

| Package  | Version |
|----------|---------|
| mcp      | 1.27.0  |
| anyio    | 4.13.0  |
| uvicorn  | 0.44.0  |
| Python   | 3.12    |
