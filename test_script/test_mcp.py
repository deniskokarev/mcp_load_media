#!/usr/bin/env python3
"""
MCP Browser tool e2e tests.

Tests browser_find and browser_read tools against test_content/.
All traffic routes through the llama-server CORS proxy (true e2e).

## Test naming convention

Tests are named {protocol}_{capability}, where the protocol prefix encodes
the sequence of service calls made by the test harness (client implicit):

  m   — MCP only            client → MCP → client
  ml  — MCP then LLM        client → MCP → client → LLM → client
  lml — LLM → MCP → LLM    client → LLM → client → MCP → client → LLM → client

Capability suffix:
  ctx_load_*   — content is loaded into LLM context and the model is asked
                 to interpret it (text, image, …)
  tool_listing — MCP tools/list schema check
  browser_find — MCP directory listing / filtering
  excluded_files — MCP exclusion / show_problems check
  read_pdf     — MCP PDF text extraction (no LLM)
  traversal_guard — MCP path security check

Glob patterns on the prefix are useful for selecting test subsets:
  "m_*"   — MCP-only tests (no LLM calls)
  "ml_*"  — MCP fetch + LLM interprets
  "lml_*" — full agentic loop (LLM drives tool selection)
  "*ctx_load*" — all context-loading tests regardless of protocol

Usage:
    .venv/bin/python -m test_script.test_mcp [--env ENV] [--llama-url URL] [pattern]

  pattern  glob matched against test names (default: * — run all)
"""
import argparse
import base64
import fnmatch
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import yaml

ROOT        = Path(__file__).parent.parent
CONTENT_DIR = ROOT / "test_content"
RUN_DIR     = ROOT / "run"
MCP_LOG     = RUN_DIR / "mcp.log"
TOKEN_FILE  = ROOT / "mcp_token.txt"
MCP_PID     = RUN_DIR / "mcp.pid"

from . import mcp as _mcp
from . import llamacpp as _llamacpp
from . import generate as _generate

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

parser = argparse.ArgumentParser()
parser.add_argument("--env", default=str(ROOT / "env.yaml"), metavar="FILE",
                    help="Path to env.yaml (default: env.yaml)")
parser.add_argument("--llama-url", default=None,
                    help="Override llama-server URL (default: from env.yaml)")
parser.add_argument("pattern", nargs="?", default="*",
                    help="Glob filter for test names (default: * — run all)")
args = parser.parse_args()

ENV_FILE = args.env

# Load env
env_cfg  = yaml.safe_load(Path(ENV_FILE).read_text())
srv      = env_cfg.get("server", {})
mcp_cfg  = env_cfg.get("mcp", {})

MCP_PORT  = int(mcp_cfg.get("port", 9090))
LLAMA_URL = args.llama_url or f"http://127.0.0.1:{srv.get('port', 8080)}"
MCP_URL   = f"http://127.0.0.1:{MCP_PORT}/mcp"

# ---------------------------------------------------------------------------
# Fixture generation
# ---------------------------------------------------------------------------

def ensure_test_content():
    _generate.generate_all()

# ---------------------------------------------------------------------------
# HTTP helpers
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


def _parse_response(r: httpx.Response) -> tuple[dict, dict]:
    content_type = r.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        data_lines = [
            line[len("data:"):].strip()
            for line in r.text.splitlines()
            if line.startswith("data:") and line[len("data:"):].strip() not in ("", "[DONE]")
        ]
        if not data_lines:
            raise RuntimeError(f"SSE response had no data lines:\n{r.text[:500]}")
        return json.loads(data_lines[0]), dict(r.headers)
    return r.json(), dict(r.headers)


def mcp_post(body: dict, session_id: str | None = None) -> tuple[dict, dict]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        **bearer_headers(),
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id

    r = httpx.post(
        f"{LLAMA_URL}/cors-proxy",
        params={"url": MCP_URL},
        headers=headers,
        content=json.dumps(body),
        timeout=30,
    )
    return _parse_response(r)


# ---------------------------------------------------------------------------
# MCP session
# ---------------------------------------------------------------------------

class McpSession:
    def __init__(self) -> None:
        self.session_id: str | None = None
        self._counter = 0

    def _id(self) -> int:
        self._counter += 1
        return self._counter

    def initialize(self) -> None:
        body = {
            "jsonrpc": "2.0", "id": self._id(), "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test_mcp", "version": "0.1"},
            },
        }
        _, headers = mcp_post(body)
        self.session_id = headers.get("mcp-session-id")
        # noinspection PyBroadException
        try:
            mcp_post(
                {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                self.session_id,
            )
        except Exception:  # fire-and-forget notification; server may not reply
            pass

    def list_tools(self) -> list[dict]:
        body = {"jsonrpc": "2.0", "id": self._id(), "method": "tools/list", "params": {}}
        result, _ = mcp_post(body, self.session_id)
        return result["result"]["tools"]

    def call_tool(self, name: str, arguments: dict) -> list[dict]:
        body = {
            "jsonrpc": "2.0", "id": self._id(), "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        result, _ = mcp_post(body, self.session_id)
        if "error" in result:
            raise RuntimeError(f"tools/call error: {result['error']}")
        return result["result"].get("content", [])


# ---------------------------------------------------------------------------
# Assertion helpers
# ---------------------------------------------------------------------------

def text_of(content: list[dict]) -> str:
    return " ".join(c.get("text", "") for c in content if c.get("type") == "text")


def assert_text_contains(content: list[dict], fragment: str, label: str) -> None:
    t = text_of(content)
    assert fragment in t, f"{label}: expected {fragment!r} in:\n{t[:600]}"


def assert_has_image(content: list[dict], label: str) -> dict:
    images = [c for c in content if c.get("type") == "image"]
    assert images, f"{label}: expected image block, got {content}"
    img = images[0]
    assert img.get("data"), f"{label}: image block has no data"
    assert img.get("mimeType", "").startswith("image/"), \
        f"{label}: unexpected mimeType {img.get('mimeType')!r}"
    return img


# ---------------------------------------------------------------------------
# LLM helpers
# ---------------------------------------------------------------------------

def ask_llm(messages: list[dict], max_tokens: int = 48) -> str:
    """Send messages to the model and return the text response."""
    r = httpx.post(
        f"{LLAMA_URL}/v1/chat/completions",
        json={"messages": messages, "temperature": 0, "max_tokens": max_tokens},
        timeout=120,
    )
    r.raise_for_status()
    msg = r.json()["choices"][0]["message"]
    return msg.get("content") or msg.get("reasoning_content") or ""


def ask_about_text(file_text: str, question: str) -> str:
    return ask_llm([{
        "role": "user",
        "content": f"Here is a text file:\n\n{file_text}\n\n{question}",
    }])


def mcp_tools_to_openai(tools: list[dict]) -> list[dict]:
    """Convert MCP tools/list entries to OpenAI function-calling format."""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("inputSchema", {"type": "object", "properties": {}}),
            },
        }
        for t in tools
    ]


def ask_about_image(img_block: dict, question: str) -> str:
    """Pass an MCP image content block to the vision model."""
    data_uri = f"data:{img_block['mimeType']};base64,{img_block['data']}"
    return ask_llm([{
        "role": "user",
        "content": [
            {"type": "image_url", "image_url": {"url": data_uri}},
            {"type": "text",      "text": question},
        ],
    }])


# ---------------------------------------------------------------------------
# Test cases
# ---------------------------------------------------------------------------

def m_tool_listing(session: McpSession) -> None:
    print("  list_tools...")
    tools = session.list_tools()
    names = {t["name"] for t in tools}
    assert "browser_find" in names and "browser_read" in names, \
        f"missing tools: {names}"
    print(f"    tools: {sorted(names)}")


def m_browser_find(session: McpSession) -> None:
    print("  browser_find (all)...")
    content = session.call_tool("browser_find", {})
    assert_text_contains(content, "|", "browser_find all: expected table")

    print("  browser_find (types=text)...")
    content = session.call_tool("browser_find", {"types": "text"})
    t = text_of(content)
    assert "|" in t, f"browser_find text: expected table, got: {t[:200]}"

    print("  browser_find (types=image)...")
    content = session.call_tool("browser_find", {"types": "image"})
    t = text_of(content)
    assert t.strip(), "browser_find image: empty response"
    assert_text_contains(content, "peter_second", "browser_find image: peter_second missing")

    print("  browser_find (name=identity.txt)...")
    content = session.call_tool("browser_find", {"name": "identity.txt"})
    assert_text_contains(content, "identity.txt", "browser_find name=identity.txt")


def m_excluded_files(session: McpSession) -> None:
    print("  browser_find (show_problems) — garbage.mp4 and garbage.zip...")
    content = session.call_tool("browser_find", {"show_problems": True})
    t = text_of(content)
    print(f"    {t[:200]!r}")
    assert "garbage.mp4" in t, f"garbage.mp4 not in problems:\n{t}"
    assert "garbage.zip" in t, f"garbage.zip not in problems:\n{t}"
    print("    excluded files confirmed")


def ml_ctx_load_text(session: McpSession) -> None:
    print("  browser_read identity.txt...")
    content = session.call_tool("browser_read", {"path": "identity.txt"})
    t = text_of(content)
    assert "Peter The Great" in t, f"unexpected content: {t!r}"
    print(f"    content: {t.strip()!r}")

    answer = ask_about_text(t, "What is the name? Reply with the name only.")
    print(f"    model: {answer!r}")
    assert "Peter" in answer and "Great" in answer, \
        f"expected 'Peter The Great' in answer, got {answer!r}"
    print("    identity.txt ✓")


def m_read_pdf(session: McpSession) -> None:
    print("  browser_read peter_fourth.pdf...")
    content = session.call_tool("browser_read", {"path": "peter_fourth.pdf"})
    t = text_of(content)
    assert "Peter The Fourth" in t, f"PDF text missing 'Peter The Fourth': {t[:300]!r}"
    print(f"    extracted: {t.strip()!r}")
    print("    peter_fourth.pdf ✓")


def ml_ctx_load_image_medium(session: McpSession) -> None:
    print("  browser_read peter_second.jpg (600×400, under MAX_IMAGE_SIDE)...")
    content = session.call_tool("browser_read", {"path": "peter_second.jpg"})
    img = assert_has_image(content, "peter_second.jpg")
    print(f"    mimeType={img['mimeType']}  data_len={len(img['data'])}")

    answer = ask_about_image(img, "What name is written in this image? Reply with the name only.")
    print(f"    model: {answer!r}")
    assert "Peter" in answer and "Second" in answer, \
        f"expected 'Peter The Second', got {answer!r}"
    print("    peter_second.jpg ✓")


def ml_ctx_load_image_large(session: McpSession) -> None:
    print("  browser_read peter_third.jpg (2000×1400, should be resized to 1280px)...")
    content = session.call_tool("browser_read", {"path": "peter_third.jpg"})
    img = assert_has_image(content, "peter_third.jpg")

    import io
    from PIL import Image
    raw     = base64.b64decode(img["data"])
    decoded = Image.open(io.BytesIO(raw))
    w, h    = decoded.size
    print(f"    returned size: {w}×{h}  (original 2000×1400)")
    assert max(w, h) <= 1280, f"image was not resized: {w}×{h}"

    answer = ask_about_image(img, "What name is written in this image? Reply with the name only.")
    print(f"    model: {answer!r}")
    assert "Peter" in answer and "Third" in answer, \
        f"expected 'Peter The Third', got {answer!r}"
    print("    peter_third.jpg ✓")


def lml_ctx_load_text(session: McpSession) -> None:
    """LLM autonomously decides which tools to call and reads identity.txt."""
    print("  lml: LLM drives tool selection → reads identity.txt...")
    tools_openai = mcp_tools_to_openai(session.list_tools())

    messages: list[dict] = [{
        "role": "user",
        "content": (
            "Use the available tools to find and read the file identity.txt, "
            "then tell me the name written in it. Reply with the name only."
        ),
    }]

    last_msg: dict = {}
    for iteration in range(6):
        r = httpx.post(
            f"{LLAMA_URL}/v1/chat/completions",
            json={
                "messages": messages,
                "tools": tools_openai,
                "tool_choice": "auto",
                "temperature": 0,
                "max_tokens": 256,
            },
            timeout=120,
        )
        r.raise_for_status()
        choice = r.json()["choices"][0]
        last_msg = choice["message"]  # noinspection PyUnusedLocal (used after loop)
        messages.append(last_msg)

        if choice["finish_reason"] != "tool_calls":
            break

        tool_calls = last_msg.get("tool_calls", [])
        print(f"    iteration {iteration+1}: model called {[tc['function']['name'] for tc in tool_calls]}")
        for tc in tool_calls:
            name = tc["function"]["name"]
            arguments = json.loads(tc["function"]["arguments"])
            content = session.call_tool(name, arguments)
            # Images come back as image blocks; pass text only to the tool result
            result_text = text_of(content) or "[image data returned]"
            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": result_text,
            })
    else:
        raise RuntimeError("agentic loop did not terminate within 6 iterations")

    final = last_msg.get("content") or ""
    print(f"    model answered: {final!r}")
    assert "Peter" in final and "Great" in final, \
        f"expected 'Peter The Great' in final answer, got: {final!r}"
    print("    lml_ctx_load_text ✓")


def m_traversal_guard(session: McpSession) -> None:
    print("  path traversal guard...")
    content = session.call_tool("browser_read", {"path": "../../etc/passwd"})
    assert_text_contains(content, "Error", "traversal guard")
    print("    rejected correctly")


# ---------------------------------------------------------------------------
# Test registry and runner
# ---------------------------------------------------------------------------

TESTS: list[tuple[str, Callable[[McpSession], None]]] = [
    ("m_tool_listing",          m_tool_listing),
    ("m_browser_find",          m_browser_find),
    ("m_excluded_files",        m_excluded_files),
    ("ml_ctx_load_text",        ml_ctx_load_text),
    ("m_read_pdf",              m_read_pdf),
    ("ml_ctx_load_image_medium", ml_ctx_load_image_medium),
    ("ml_ctx_load_image_large",  ml_ctx_load_image_large),
    ("lml_ctx_load_text",       lml_ctx_load_text),
    ("m_traversal_guard",       m_traversal_guard),
]


def run_tests(session: McpSession, pattern: str = "*") -> None:
    selected = [(name, fn) for name, fn in TESTS if fnmatch.fnmatch(name, pattern)]
    if not selected:
        sys.exit(f"No tests match pattern {pattern!r}. Available: {[n for n, _ in TESTS]}")
    for name, fn in selected:
        fn(session)
    n = len(selected)
    print(f"\n  {n} test{'s' if n != 1 else ''} passed.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    RUN_DIR.mkdir(exist_ok=True)

    ensure_test_content()

    _llamacpp.do_status(ENV_FILE)
    _mcp.do_start(ENV_FILE)

    print(f"\nMCP session (via {LLAMA_URL}/cors-proxy)...")
    try:
        session = McpSession()
        print("  initialize...")
        session.initialize()
        print(f"  session={session.session_id or '(none)'}")
        print()
        run_tests(session, args.pattern)
    except Exception as e:
        print("\nServer log tail:")
        print(MCP_LOG.read_text()[-800:] or "  (empty)")
        sys.exit(f"FAIL: {e}")
    finally:
        _mcp.do_stop()

    print("\nPASS")


if __name__ == "__main__":
    main()
