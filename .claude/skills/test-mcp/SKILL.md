---
name: test-mcp
description: Run the MCP end-to-end test. Checks if llama-server and MCP server are running, restarts whichever is needed, runs test_mcp.py, and verifies the structured log entry. Use when asked to run tests, test mcp, or check if everything is working.
---

## Steps

1. **Check llama-server**:
   ```bash
   curl -s http://127.0.0.1:8080/health
   ```
   - `{"status":"ok"}` → proceed.
   - Down or unhealthy → invoke `/start-llamacpp` first (default: `Qwen_3_4b-Q8_0.gguf`).

2. **Check MCP server**:
   ```bash
   kill -0 $(cat run/mcp.pid 2>/dev/null) 2>/dev/null && echo up || echo down
   ```
   - Down → invoke `/start-mcp`.
   - Up but stale (code changed since last start) → restart anyway via `/start-mcp`.

3. **Run the test**:
   ```bash
   .venv/bin/python test_script/test_mcp.py [--mcp-port PORT] [--llama-url URL] [--token-file FILE]
   ```
   The test manages MCP server lifecycle itself if it isn't already running.

4. **Interpret result**
   - `PASS` → report the assertions that passed:
     - `finish_reason: tool_calls` — model issued a structured call
     - `tool result: 'hello from mcp'` — MCP server was actually invoked via proxy
     - log entry confirmed — structured entry written to `run/mcp.log`
   - `FAIL` → show the error and tail `run/mcp.log`. Diagnose:
     - `/cors-proxy not found` → llama-server started without `--webui-mcp-proxy`
       (restart via `/start-llamacpp`)
     - `finish_reason: stop` → wrong model or missing `--jinja`
     - MCP server didn't start → port already in use
     - log entry missing → server ran but logging broke

## How the test works

`test_mcp.py` is a **true E2E test**: all traffic from the test script goes to
`:8080`. MCP calls (initialize, list_tools, call_tool) go through the
llama-server CORS proxy at `/cors-proxy?url=http://127.0.0.1:9090/mcp`.
llama-server makes the actual TCP connection to `:9090`.

This mirrors exactly what the WebUI JavaScript does.

## Notes

- llama-server stays running between test runs — no need to restart unless switching model.
- `run/mcp.log` is truncated at the start of each test run by the test script itself.
- See `docs/testing.md` for full architecture and what is not covered.

## Auth policy

**NEVER pass `--DANGER-disable-auth` during testing.** Auth must always be active.
The test script reads `mcp_token.txt` and passes the token automatically.

`--DANGER-disable-auth` is a last-resort troubleshooting tool only. If you are
about to use it, stop and tell the user explicitly:

> "I am about to start the MCP server without authentication. This means any
> process on this machine can invoke MCP tools. I'll re-enable auth as soon as
> the issue is diagnosed."

Then re-enable auth immediately after.
