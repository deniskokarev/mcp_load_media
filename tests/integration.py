"""
Integration tests for mcp-browser.

Tests browser_find and browser_read tools against test_content/.
MCP→LLM traffic routes through the llama-server CORS proxy.

## Test naming convention

Tests are named test_{protocol}_{capability}, where the protocol prefix encodes
the sequence of service calls made by the test:

  m   — MCP only            client → MCP → client
  ml  — MCP then LLM        client → MCP → client → LLM → client
  lml — LLM → MCP → LLM    client → LLM → client → MCP → client → LLM → client

Capability suffix:
  ctx_load_*    — content is loaded into LLM context and the model interprets it
  tool_listing  — MCP tools/list schema check
  browser_find  — MCP directory listing / filtering
  excluded_files — MCP exclusion / show_problems check
  read_pdf      — MCP PDF text extraction (no LLM)
  traversal_guard — MCP path security check

## Setup

setUpClass:  generate test content → start llama-server → start MCP server in thread
tearDownClass: stop MCP thread → stop llama-server
setUp: fresh McpSession per test (initialized)

## Run

    # All tests
    .venv/bin/python -m unittest tests.integration

    # Single test
    .venv/bin/python -m unittest tests.integration.IntegrationTests.test_m_tool_listing

    # Or via the /test-mcp skill (restarts services if needed)
"""
import base64
import io
import json
import threading
import time
import unittest
import uuid
from pathlib import Path

import httpx
import uvicorn
import yaml

from . import llamacpp as _llamacpp
from . import generate as _generate

ROOT        = Path(__file__).parent.parent
CONTENT_DIR = ROOT / "test_content"
RUN_DIR     = ROOT / "run"
ENV_FILE    = str(ROOT / "env.yaml")

# Load env config once at module level
_env_cfg = yaml.safe_load(Path(ENV_FILE).read_text())
_srv     = _env_cfg.get("server", {})
_mcp_cfg = _env_cfg.get("mcp", {})

MCP_PORT  = int(_mcp_cfg.get("port", 9090))
LLAMA_URL = f"http://127.0.0.1:{_srv.get('port', 8080)}"
MCP_URL   = f"http://127.0.0.1:{MCP_PORT}/mcp"

# ---------------------------------------------------------------------------
# HTTP / MCP helpers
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


def _llamacpp_log_tail(n: int = 15) -> str:
    """Return the last n lines of the llama-server log as a diagnostic string."""
    log_file = RUN_DIR / "llamacpp.log"
    if not log_file.exists():
        return "(no llamacpp.log found)"
    lines = log_file.read_text().splitlines()
    tail = "\n".join(lines[-n:])
    return f"llama-server log tail:\n{tail}"


def mcp_post(body: dict, session_id: str | None = None, token: str | None = None) -> tuple[dict, dict]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        r = httpx.post(
            f"{LLAMA_URL}/cors-proxy",
            params={"url": MCP_URL},
            headers=headers,
            content=json.dumps(body),
            timeout=30,
        )
    except (httpx.ConnectError, httpx.RemoteProtocolError) as e:
        raise RuntimeError(f"llama-server unreachable: {e}\n{_llamacpp_log_tail()}") from e
    return _parse_response(r)


class McpSession:
    def __init__(self, token: str | None = None) -> None:
        self.session_id: str | None = None
        self._counter = 0
        self._token = token

    def _id(self) -> int:
        self._counter += 1
        return self._counter

    def initialize(self) -> None:
        body = {
            "jsonrpc": "2.0", "id": self._id(), "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "integration", "version": "0.1"},
            },
        }
        _, headers = mcp_post(body, token=self._token)
        self.session_id = headers.get("mcp-session-id")
        # noinspection PyBroadException
        try:
            mcp_post(
                {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                self.session_id,
                token=self._token,
            )
        except Exception:  # fire-and-forget notification; server may not reply
            pass

    def close(self) -> None:
        # The MCP streamable-http spec allows DELETE to terminate a session,
        # but FastMCP (json_response=True) does not implement it, so there is
        # nothing to send here.
        pass

    def list_tools(self) -> list[dict]:
        body = {"jsonrpc": "2.0", "id": self._id(), "method": "tools/list", "params": {}}
        result, _ = mcp_post(body, self.session_id, token=self._token)
        return result["result"]["tools"]

    def call_tool(self, name: str, arguments: dict) -> list[dict]:
        body = {
            "jsonrpc": "2.0", "id": self._id(), "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        result, _ = mcp_post(body, self.session_id, token=self._token)
        if "error" in result:
            raise RuntimeError(f"tools/call error: {result['error']}")
        return result["result"].get("content", [])


# ---------------------------------------------------------------------------
# Assertion / LLM helpers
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


def ask_llm(messages: list[dict], max_tokens: int = 48) -> str:
    try:
        r = httpx.post(
            f"{LLAMA_URL}/v1/chat/completions",
            json={"messages": messages, "temperature": 0, "max_tokens": max_tokens},
            timeout=120,
        )
    except (httpx.ConnectError, httpx.RemoteProtocolError) as e:
        raise RuntimeError(f"llama-server unreachable: {e}\n{_llamacpp_log_tail()}") from e
    r.raise_for_status()
    msg = r.json()["choices"][0]["message"]
    return msg.get("content") or msg.get("reasoning_content") or ""


def ask_about_text(file_text: str, question: str) -> str:
    return ask_llm([{
        "role": "user",
        "content": f"Here is a text file:\n\n{file_text}\n\n{question}",
    }])


def mcp_tools_to_openai(tools: list[dict]) -> list[dict]:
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
    data_uri = f"data:{img_block['mimeType']};base64,{img_block['data']}"
    return ask_llm([{
        "role": "user",
        "content": [
            {"type": "image_url", "image_url": {"url": data_uri}},
            {"type": "text",      "text": question},
        ],
    }])


# ---------------------------------------------------------------------------
# Test class
# ---------------------------------------------------------------------------

class IntegrationTests(unittest.TestCase):
    """
    Deep integration tests: llama-server + in-thread MCP server + generated fixtures.

    Both servers are shared across all tests; each test gets a fresh McpSession.
    """
    _mcp_server: uvicorn.Server
    _mcp_thread: threading.Thread
    _token: str

    @classmethod
    def setUpClass(cls) -> None:
        RUN_DIR.mkdir(exist_ok=True)

        # 1. Generate test fixtures (idempotent — skips existing files)
        _generate.generate_all()

        # 2. Start llama-server
        try:
            _llamacpp.do_start(ENV_FILE)
        except SystemExit as e:
            raise unittest.SkipTest(f"llama-server unavailable: {e}") from None

        # 3. Start MCP server in a thread with a fresh random token
        from dkv.mcp import build_mcp
        from dkv.mcp import config as _cfg

        cls._token = str(uuid.uuid4())
        mcp = build_mcp(
            host="127.0.0.1",
            port=MCP_PORT,
            base_dir=CONTENT_DIR,
            text_only=False,
            max_output_bytes=_cfg.MAX_OUTPUT_BYTES,
            max_image_side=_cfg.MAX_IMAGE_SIDE,
            token=cls._token,
        )
        app = mcp.streamable_http_app()
        uv_config = uvicorn.Config(app, host="127.0.0.1", port=MCP_PORT, log_level="warning")
        cls._mcp_server = uvicorn.Server(uv_config)
        cls._mcp_thread = threading.Thread(target=cls._mcp_server.run, daemon=True)
        cls._mcp_thread.start()

        if not wait_for_http(MCP_URL, timeout=10.0):
            cls._mcp_server.should_exit = True
            cls._mcp_thread.join(timeout=5)
            raise RuntimeError("MCP server did not start within 10 s")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._mcp_server.should_exit = True
        cls._mcp_thread.join(timeout=10)
        _llamacpp.do_stop()

    def setUp(self) -> None:
        self.session = McpSession(token=self._token)
        self.session.initialize()

    def tearDown(self) -> None:
        self.session.close()

    # -----------------------------------------------------------------------
    # m_ tests — MCP only (client → MCP → client)
    # -----------------------------------------------------------------------

    def test_m_auth_rejected(self) -> None:
        """MCP server must reject requests with a missing or wrong bearer token."""
        _body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        _headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}

        # No token
        r = httpx.post(MCP_URL, headers=_headers, content=_body, timeout=10)
        self.assertEqual(r.status_code, 401, f"expected 401 with no token, got {r.status_code}")

        # Wrong token
        r = httpx.post(
            MCP_URL,
            headers={**_headers, "Authorization": "Bearer wrong-token"},
            content=_body,
            timeout=10,
        )
        self.assertEqual(r.status_code, 401, f"expected 401 with wrong token, got {r.status_code}")

    def test_m_tool_listing(self) -> None:
        tools = self.session.list_tools()
        names = {t["name"] for t in tools}
        self.assertIn("browser_find", names)
        self.assertIn("browser_read", names)

    def test_m_browser_find(self) -> None:
        content = self.session.call_tool("browser_find", {})
        assert_text_contains(content, "|", "browser_find all: expected table")

        content = self.session.call_tool("browser_find", {"types": "text"})
        self.assertIn("|", text_of(content), "browser_find text: expected table")

        content = self.session.call_tool("browser_find", {"types": "image"})
        assert_text_contains(content, "peter_second", "browser_find image: peter_second missing")

        content = self.session.call_tool("browser_find", {"name": "identity.txt"})
        assert_text_contains(content, "identity.txt", "browser_find name=identity.txt")

    def test_m_excluded_files(self) -> None:
        content = self.session.call_tool("browser_find", {"show_problems": True})
        t = text_of(content)
        self.assertIn("garbage.mp4", t, f"garbage.mp4 not in problems:\n{t}")
        self.assertIn("garbage.zip", t, f"garbage.zip not in problems:\n{t}")

    def test_m_read_pdf(self) -> None:
        content = self.session.call_tool("browser_read", {"path": "peter_fourth.pdf"})
        t = text_of(content)
        self.assertIn("Peter The Fourth", t,
                      f"PDF text missing 'Peter The Fourth': {t[:300]!r}")

    def test_m_traversal_guard(self) -> None:
        content = self.session.call_tool("browser_read", {"path": "../../etc/passwd"})
        assert_text_contains(content, "Error", "traversal guard")

    # -----------------------------------------------------------------------
    # ml_ tests — MCP fetch → LLM interprets (client → MCP → client → LLM → client)
    # -----------------------------------------------------------------------

    def test_ml_ctx_load_text(self) -> None:
        content = self.session.call_tool("browser_read", {"path": "identity.txt"})
        t = text_of(content)
        self.assertIn("Peter The Great", t, f"unexpected content: {t!r}")

        answer = ask_about_text(t, "What is the full name? Reply with the full name only.")
        self.assertIn("Peter", answer, f"expected 'Peter' in LLM answer: {answer!r}")
        self.assertIn("Great",  answer, f"expected 'Great' in LLM answer: {answer!r}")

    def test_ml_ctx_load_image_medium(self) -> None:
        content = self.session.call_tool("browser_read", {"path": "peter_second.jpg"})
        img = assert_has_image(content, "peter_second.jpg")

        answer = ask_about_image(img, "What name is written in this image? Reply with the name only.")
        self.assertIn("Peter",  answer, f"expected 'Peter' in LLM answer: {answer!r}")
        self.assertIn("Second", answer, f"expected 'Second' in LLM answer: {answer!r}")

    def test_ml_ctx_load_image_large(self) -> None:
        from PIL import Image

        content = self.session.call_tool("browser_read", {"path": "peter_third.jpg"})
        img = assert_has_image(content, "peter_third.jpg")

        raw     = base64.b64decode(img["data"])
        decoded = Image.open(io.BytesIO(raw))
        w, h    = decoded.size
        self.assertLessEqual(max(w, h), 1280,
                             f"image was not resized to ≤1280 px: returned {w}×{h}")

        answer = ask_about_image(img, "What name is written in this image? Reply with the name only.")
        self.assertIn("Peter", answer, f"expected 'Peter' in LLM answer: {answer!r}")
        self.assertIn("Third", answer, f"expected 'Third' in LLM answer: {answer!r}")

    # -----------------------------------------------------------------------
    # lml_ tests — LLM drives tool selection (full agentic loop)
    # -----------------------------------------------------------------------

    def test_lml_ctx_load_text(self) -> None:
        """LLM autonomously decides which tools to call and reads identity.txt."""
        tools_openai = mcp_tools_to_openai(self.session.list_tools())
        messages: list[dict] = [{
            "role": "user",
            "content": (
                "Use the available tools to find and read the file identity.txt, "
                "then tell me the name written in it. Reply with the name only."
            ),
        }]

        last_msg: dict = {}
        for _iteration in range(6):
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
            choice   = r.json()["choices"][0]
            last_msg = choice["message"]  # noinspection PyUnusedLocal (used after loop)
            messages.append(last_msg)

            if choice["finish_reason"] != "tool_calls":
                break

            for tc in last_msg.get("tool_calls", []):
                name      = tc["function"]["name"]
                arguments = json.loads(tc["function"]["arguments"])
                content   = self.session.call_tool(name, arguments)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": text_of(content) or "[image data returned]",
                })
        else:
            self.fail("agentic loop did not terminate within 6 iterations")

        final = last_msg.get("content") or ""
        self.assertIn("Peter", final, f"expected 'Peter' in final answer: {final!r}")
        self.assertIn("Great",  final, f"expected 'Great' in final answer: {final!r}")
