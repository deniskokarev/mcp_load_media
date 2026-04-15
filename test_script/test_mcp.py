#!/usr/bin/env python3
"""
MCP Browser tool e2e tests.

Tests browser_find and browser_read tools against test_content/.
By default connects via the llama-server CORS proxy (true e2e).
Use --no-proxy to connect directly (no llama-server required, skips vision tests).

Test cases:
  browser_find     — all/text/image/glob filters, show_problems (excluded files)
  browser_read     — text (identity.txt), PDF (peter_fourth.pdf)
  browser_read     — medium image peter_second.jpg → vision: "Peter The Second"
  browser_read     — large image peter_third.jpg (>1280px, resized) → vision: "Peter The Third"
  show_problems    — garbage.mp4 and garbage.zip must appear as excluded
  path traversal   — ../../etc/passwd must be rejected

Usage:
    .venv/bin/python test_script/test_mcp.py [--mcp-port PORT] [--base-dir DIR]
                                             [--llama-url URL] [--no-proxy]
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT        = Path(__file__).parent.parent
VENV_PYTHON = ROOT / ".venv/bin/python"
SRC_DIR     = ROOT / "src"
CONTENT_DIR = ROOT / "test_content"
RUN_DIR     = ROOT / "run"
MCP_LOG     = RUN_DIR / "mcp.log"
TOKEN_FILE  = ROOT / "mcp_token.txt"

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

parser = argparse.ArgumentParser()
parser.add_argument("--mcp-port", type=int, default=9091,
                    help="Port to run the MCP server on (default: 9091)")
parser.add_argument("--base-dir", default=str(CONTENT_DIR),
                    help="base_dir to pass to dkv.mcp (default: test_content/)")
parser.add_argument("--token-file", default=str(TOKEN_FILE))
parser.add_argument("--llama-url", default="http://127.0.0.1:8080")
parser.add_argument("--no-proxy", action="store_true",
                    help="Connect directly to the MCP server (skips vision tests)")
args = parser.parse_args()

MCP_PORT   = args.mcp_port
BASE_DIR   = args.base_dir
TOKEN_FILE = Path(args.token_file)
MCP_URL    = f"http://127.0.0.1:{MCP_PORT}/mcp"
LLAMA_URL  = args.llama_url
USE_PROXY  = not args.no_proxy

# ---------------------------------------------------------------------------
# Fixture generation
# ---------------------------------------------------------------------------

def ensure_test_content():
    """Generate binary fixtures if any are missing."""
    needed = ["peter_second.jpg", "peter_third.jpg", "peter_fourth.pdf",
              "garbage.mp4", "garbage.zip"]
    if all((CONTENT_DIR / f).exists() for f in needed):
        return
    print("Generating test fixtures...")
    result = subprocess.run(
        [str(VENV_PYTHON), str(CONTENT_DIR / "generate.py")],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        sys.exit(f"ERROR: fixture generation failed:\n{result.stderr}")
    print(result.stdout.strip())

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

    if USE_PROXY:
        r = httpx.post(
            f"{LLAMA_URL}/cors-proxy",
            params={"url": MCP_URL},
            headers=headers,
            content=json.dumps(body),
            timeout=30,
        )
    else:
        r = httpx.post(MCP_URL, headers=headers, content=json.dumps(body), timeout=30)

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
        try:
            mcp_post(
                {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                self.session_id,
            )
        except Exception:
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

def test_tool_listing(session: McpSession) -> None:
    print("  list_tools...")
    tools = session.list_tools()
    names = {t["name"] for t in tools}
    assert "browser_find" in names and "browser_read" in names, \
        f"missing tools: {names}"
    print(f"    tools: {sorted(names)}")


def test_browser_find(session: McpSession) -> None:
    base = Path(BASE_DIR)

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


def test_excluded_files(session: McpSession) -> None:
    print("  browser_find (show_problems) — garbage.mp4 and garbage.zip...")
    content = session.call_tool("browser_find", {"show_problems": True})
    t = text_of(content)
    print(f"    {t[:200]!r}")
    assert "garbage.mp4" in t, f"garbage.mp4 not in problems:\n{t}"
    assert "garbage.zip" in t, f"garbage.zip not in problems:\n{t}"
    print("    excluded files confirmed")


def test_read_text(session: McpSession) -> None:
    print("  browser_read identity.txt...")
    content = session.call_tool("browser_read", {"path": "identity.txt"})
    t = text_of(content)
    assert "Peter The Great" in t, f"unexpected content: {t!r}"
    print(f"    content: {t.strip()!r}")

    if USE_PROXY:
        answer = ask_about_text(t, "What is the name? Reply with the name only.")
        print(f"    model: {answer!r}")
        assert "Peter" in answer and "Great" in answer, \
            f"expected 'Peter The Great' in answer, got {answer!r}"
        print("    identity.txt ✓")


def test_read_pdf(session: McpSession) -> None:
    print("  browser_read peter_fourth.pdf...")
    content = session.call_tool("browser_read", {"path": "peter_fourth.pdf"})
    t = text_of(content)
    assert "Peter The Fourth" in t, f"PDF text missing 'Peter The Fourth': {t[:300]!r}"
    print(f"    extracted: {t.strip()!r}")
    print("    peter_fourth.pdf ✓")


def test_read_medium_image(session: McpSession) -> None:
    print("  browser_read peter_second.jpg (600×400, under MAX_IMAGE_SIDE)...")
    content = session.call_tool("browser_read", {"path": "peter_second.jpg"})
    img = assert_has_image(content, "peter_second.jpg")
    print(f"    mimeType={img['mimeType']}  data_len={len(img['data'])}")

    if USE_PROXY:
        answer = ask_about_image(img, "What name is written in this image? Reply with the name only.")
        print(f"    model: {answer!r}")
        assert "Peter" in answer and "Second" in answer, \
            f"expected 'Peter The Second', got {answer!r}"
        print("    peter_second.jpg ✓")


def test_read_large_image(session: McpSession) -> None:
    print("  browser_read peter_third.jpg (2000×1400, should be resized to 1280px)...")
    content = session.call_tool("browser_read", {"path": "peter_third.jpg"})
    img = assert_has_image(content, "peter_third.jpg")

    # Verify the image was actually resized
    import struct
    raw = base64.b64decode(img["data"])
    # JPEG dimensions are in SOF0 marker — use PIL instead
    from PIL import Image
    import io
    decoded = Image.open(io.BytesIO(raw))
    w, h = decoded.size
    print(f"    returned size: {w}×{h}  (original 2000×1400)")
    assert max(w, h) <= 1280, f"image was not resized: {w}×{h}"

    if USE_PROXY:
        answer = ask_about_image(img, "What name is written in this image? Reply with the name only.")
        print(f"    model: {answer!r}")
        assert "Peter" in answer and "Third" in answer, \
            f"expected 'Peter The Third', got {answer!r}"
        print("    peter_third.jpg ✓")


def test_traversal_guard(session: McpSession) -> None:
    print("  path traversal guard...")
    content = session.call_tool("browser_read", {"path": "../../etc/passwd"})
    assert_text_contains(content, "Error", "traversal guard")
    print("    rejected correctly")


def run_all_tests(session: McpSession) -> None:
    test_tool_listing(session)
    test_browser_find(session)
    test_excluded_files(session)
    test_read_text(session)
    test_read_pdf(session)
    test_read_medium_image(session)
    test_read_large_image(session)
    test_traversal_guard(session)
    print("\n  All assertions passed.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    RUN_DIR.mkdir(exist_ok=True)

    # ── Generate fixtures if needed ──────────────────────────────────────────
    ensure_test_content()

    # ── Check llama-server (proxy mode) ──────────────────────────────────────
    if USE_PROXY:
        print(f"Checking llama-server at {LLAMA_URL}...")
        if not wait_for_http(f"{LLAMA_URL}/health", timeout=5):
            sys.exit(
                f"ERROR: llama-server not reachable at {LLAMA_URL}\n"
                "Start it first, or use --no-proxy to skip proxy + vision tests."
            )
        print("  llama-server up")
        r = httpx.post(f"{LLAMA_URL}/cors-proxy?url=http://127.0.0.1:1/",
                       timeout=3, content="{}", headers={"Content-Type": "application/json"})
        if r.status_code == 404:
            sys.exit("ERROR: /cors-proxy not found — restart llama-server with --webui-mcp-proxy")
    else:
        print("(direct mode — proxy + vision tests skipped)")

    # ── Start MCP server ─────────────────────────────────────────────────────
    print(f"Starting dkv.mcp on port {MCP_PORT}, base_dir={BASE_DIR}...")
    MCP_LOG.write_text("")
    proc = subprocess.Popen(
        [
            str(VENV_PYTHON), "-m", "dkv.mcp",
            "--port", str(MCP_PORT),
            "--log", str(MCP_LOG),
            "--token-file", str(TOKEN_FILE),
            "--base-dir", BASE_DIR,
        ],
        env={**os.environ, "PYTHONPATH": str(SRC_DIR)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    if not wait_for_http(MCP_URL, timeout=10):
        proc.terminate()
        print("Server log:")
        print(MCP_LOG.read_text()[-800:])
        sys.exit("ERROR: dkv.mcp did not start")
    print("  server up")

    transport = f"via {LLAMA_URL}/cors-proxy" if USE_PROXY else "direct"
    print(f"\nMCP session ({transport})...")
    try:
        session = McpSession()
        print("  initialize...")
        session.initialize()
        print(f"  session={session.session_id or '(none)'}")
        print()
        run_all_tests(session)
    except Exception as e:
        print(f"\nServer log tail:")
        print(MCP_LOG.read_text()[-800:] or "  (empty)")
        sys.exit(f"FAIL: {e}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()

    print("\nPASS")


if __name__ == "__main__":
    main()
