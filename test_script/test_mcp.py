#!/usr/bin/env python3
"""
True E2E test: test script only talks to :8080 (llama-server).
All MCP traffic goes through the llama-server CORS proxy at /cors-proxy?url=<target>.

This replicates what the WebUI JavaScript does:
  - MCP session management via :8080/cors-proxy?url=http://127.0.0.1:9090/mcp
  - Model inference via :8080/v1/chat/completions
  - No direct connection from test script to :9090

Flow:
  1. POST /cors-proxy → initialize MCP session, get Mcp-Session-Id
  2. POST /cors-proxy → tools/list
  3. POST /v1/chat/completions with tools payload → finish_reason: tool_calls
  4. POST /cors-proxy → tools/call (tool execution through proxy)
  5. POST /v1/chat/completions with tool result → final response

Prerequisites:
  - llama-server running on :8080 with --webui-mcp-proxy (started by start_llamacpp.py)
  - MCP server running on :9090 (started by start_mcp.py)

Usage:
    .venv/bin/python test_script/test_mcp.py [--llama-url URL] [--mcp-url URL]
                                             [--mcp-port PORT] [--token-file FILE]
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).parent.parent
VENV_PYTHON = ROOT / ".venv/bin/python"
SERVER_SCRIPT = ROOT / "mcp_server_main.py"
RUN_DIR = ROOT / "run"
MCP_LOG = RUN_DIR / "mcp.log"

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

parser = argparse.ArgumentParser(description="True E2E MCP test (all traffic via :8080)")
parser.add_argument("--llama-url", default="http://127.0.0.1:8080")
parser.add_argument("--mcp-url", default="http://127.0.0.1:9090/mcp",
                    help="MCP server URL as seen by llama-server (proxied)")
parser.add_argument("--mcp-port", type=int, default=9090,
                    help="Port to start MCP server on if not already running")
parser.add_argument("--token-file", default=str(ROOT / "mcp_token.txt"), metavar="FILE")
args = parser.parse_args()

LLAMA_URL = args.llama_url
MCP_URL = args.mcp_url
PROXY_BASE = f"{LLAMA_URL}/cors-proxy"
TOKEN_FILE = Path(args.token_file)
MCP_PORT = args.mcp_port


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def wait_for_http(url: str, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            httpx.get(url, timeout=1.0)
            return True
        except httpx.ReadTimeout:
            return True
        except (httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.3)
    return False


def bearer_headers() -> dict:
    if TOKEN_FILE.exists():
        return {"Authorization": f"Bearer {TOKEN_FILE.read_text().strip()}"}
    return {}


def proxy_post(body: dict, session_id: str | None = None) -> tuple[dict, dict]:
    """POST to MCP server through the llama-server CORS proxy.

    Returns (response_body, response_headers).
    Handles both JSON and SSE response formats.
    """
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        **bearer_headers(),
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id

    r = httpx.post(
        PROXY_BASE,
        params={"url": MCP_URL},
        headers=headers,
        content=json.dumps(body),
        timeout=30,
    )

    content_type = r.headers.get("content-type", "")

    if "text/event-stream" in content_type:
        data_lines = [
            line[len("data:"):].strip()
            for line in r.text.splitlines()
            if line.startswith("data:") and line[len("data:"):].strip() not in ("", "[DONE]")
        ]
        if not data_lines:
            raise RuntimeError(f"SSE response had no data lines:\n{r.text[:500]}")
        result = json.loads(data_lines[0])
    else:
        result = r.json()

    return result, dict(r.headers)


def assert_log_entry(log_path: Path, pattern: str) -> None:
    if not log_path.exists():
        raise AssertionError(f"Log file not found: {log_path}")
    content = log_path.read_text()
    if pattern not in content:
        raise AssertionError(
            f"Expected log entry {pattern!r} not found in {log_path}\n"
            f"Log tail:\n{chr(10).join(content.splitlines()[-10:])}"
        )


# ---------------------------------------------------------------------------
# MCP session (raw JSON-RPC, no SDK transport layer)
# ---------------------------------------------------------------------------

class McpSession:
    """Minimal MCP streamable-HTTP client via the llama-server CORS proxy."""

    def __init__(self) -> None:
        self.session_id: str | None = None
        self._counter = 0

    def _next_id(self) -> int:
        self._counter += 1
        return self._counter

    def initialize(self) -> dict:
        body = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test_mcp", "version": "0.1"},
            },
        }
        result, headers = proxy_post(body)
        self.session_id = headers.get("mcp-session-id")
        notif = {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
        try:
            proxy_post(notif, self.session_id)
        except Exception:
            pass  # notifications may get 202 with no body
        return result

    def list_tools(self) -> list[dict]:
        body = {"jsonrpc": "2.0", "id": self._next_id(), "method": "tools/list", "params": {}}
        result, _ = proxy_post(body, self.session_id)
        if "error" in result:
            raise RuntimeError(f"tools/list error: {result['error']}")
        return result["result"]["tools"]

    def call_tool(self, name: str, arguments: dict) -> str:
        body = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        result, _ = proxy_post(body, self.session_id)
        if "error" in result:
            raise RuntimeError(f"tools/call error: {result['error']}")
        content = result["result"].get("content", [])
        return content[0]["text"] if content else ""


def mcp_tool_to_openai(tool: dict) -> dict:
    return {
        "type": "function",
        "function": {
            "name": tool["name"],
            "description": tool.get("description", ""),
            "parameters": tool.get("inputSchema", {}),
        },
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    RUN_DIR.mkdir(exist_ok=True)

    # ── Check llama-server ──────────────────────────────────────────────────
    print(f"Checking llama-server at {LLAMA_URL}...")
    if not wait_for_http(f"{LLAMA_URL}/health", timeout=5):
        sys.exit(
            f"ERROR: llama-server not reachable at {LLAMA_URL}\n"
            f"Start it with: test_script/start_llamacpp.py"
        )
    print("  llama-server is up")

    r = httpx.post(f"{PROXY_BASE}?url=http://127.0.0.1:1/", timeout=3,
                   content="{}", headers={"Content-Type": "application/json"})
    if r.status_code == 404:
        sys.exit(
            "ERROR: /cors-proxy not found.\n"
            "Start llama-server with --webui-mcp-proxy flag (start_llamacpp.py does this)."
        )

    # ── Check / start MCP server ────────────────────────────────────────────
    print(f"Checking MCP server at {MCP_URL}...")
    mcp_running = wait_for_http(MCP_URL, timeout=2)
    if not mcp_running:
        print(f"  not up — starting {SERVER_SCRIPT.name} on port {MCP_PORT}...")
        MCP_LOG.write_text("")
        proc = subprocess.Popen(
            [str(VENV_PYTHON), str(SERVER_SCRIPT), "--port", str(MCP_PORT),
             "--log", str(MCP_LOG), "--token-file", str(TOKEN_FILE)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if not wait_for_http(MCP_URL, timeout=10):
            proc.terminate()
            sys.exit("ERROR: MCP server did not start — check run/mcp.log")
        print("  MCP server up")
    else:
        proc = None
        MCP_LOG.write_text("")
        print("  MCP server already running")

    try:
        # ── MCP session via proxy ───────────────────────────────────────────
        print("\nMCP session (all traffic via :8080/cors-proxy)...")
        session = McpSession()

        print("  initialize...")
        session.initialize()
        print(f"  session={session.session_id or '(none)'}")

        print("  list_tools...")
        tools = session.list_tools()
        tool_names = [t["name"] for t in tools]
        assert tools, "No tools returned"
        print(f"  tools: {tool_names}")

        openai_tools = [mcp_tool_to_openai(t) for t in tools]

        # ── Round 1 ─────────────────────────────────────────────────────────
        messages = [
            {"role": "user", "content": "Call the hello_world tool and tell me what it returned."}
        ]
        payload: dict = {
            "messages": messages,
            "tools": openai_tools,
            "tool_choice": "auto",
            "temperature": 0,
            "max_tokens": 256,
        }

        print("\n  POST /v1/chat/completions (round 1)...")
        r1 = httpx.post(f"{LLAMA_URL}/v1/chat/completions", json=payload, timeout=120)
        r1.raise_for_status()
        resp1 = r1.json()
        choice = resp1["choices"][0]
        assistant_msg = choice["message"]
        finish = choice.get("finish_reason", "")
        messages.append(assistant_msg)

        print(f"  finish_reason: {finish!r}")
        assert finish == "tool_calls", (
            f"Expected finish_reason=tool_calls, got {finish!r}. "
            f"Content: {assistant_msg.get('content', '')!r}"
        )

        # ── Execute tool calls via proxy ────────────────────────────────────
        tool_calls = assistant_msg.get("tool_calls", [])
        assert tool_calls, "finish_reason=tool_calls but tool_calls list is empty"

        tool_results: dict[str, str] = {}
        for tc in tool_calls:
            fn = tc["function"]
            name = fn["name"]
            args_parsed = json.loads(fn.get("arguments") or "{}")
            print(f"  calling {name}({args_parsed}) via proxy...")
            text = session.call_tool(name, args_parsed)
            print(f"  tool result: {text!r}")
            tool_results[name] = text
            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": text,
            })

        assert tool_results.get("hello_world") == "hello from mcp", (
            f"Unexpected tool result: {tool_results!r}"
        )

        # ── Round 2 ─────────────────────────────────────────────────────────
        payload2: dict = {"messages": messages, "temperature": 0, "max_tokens": 256}

        print("\n  POST /v1/chat/completions (round 2)...")
        r2 = httpx.post(f"{LLAMA_URL}/v1/chat/completions", json=payload2, timeout=120)
        r2.raise_for_status()
        resp2 = r2.json()
        msg2 = resp2["choices"][0]["message"]
        final = msg2.get("content") or msg2.get("reasoning_content") or ""
        print(f"  final response: {final[:120]!r}")
        assert final, "Round 2 returned empty response"

        # ── Log assertion ────────────────────────────────────────────────────
        print("\n  checking run/mcp.log for tool_call entry...")
        assert_log_entry(MCP_LOG, "tool_call hello_world()")
        print("  log entry confirmed")

    except Exception as e:
        print(f"\nMCP log tail:")
        if MCP_LOG.exists():
            print(MCP_LOG.read_text()[-800:] or "  (empty)")
        sys.exit(f"FAIL: {e}")
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("\nPASS")


if __name__ == "__main__":
    main()
