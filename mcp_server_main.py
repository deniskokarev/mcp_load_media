"""MCP server entry point — grows to hold browser_list_dir / browser_read_file.
Currently: single hello_world tool for Phase 0 pipeline verification.

Usage:
    .venv/bin/python mcp_server_main.py [--port PORT] [--log FILE] [--token-file FILE]
                                        [--DANGER-disable-auth]

Auth is enabled by default. mcp_token.txt is auto-generated on first run.
Every SSE connection must present: Authorization: Bearer <token>
"""
import argparse
import logging
import os
import uuid
from pathlib import Path

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

_parser = argparse.ArgumentParser(description="MCP server")
_parser.add_argument("--host", default="127.0.0.1",
                     help="Bind address (default: 127.0.0.1). Use 0.0.0.0 only when remote access is needed.")
_parser.add_argument("--port", type=int, default=int(os.environ.get("MCP_PORT", "9090")))
_parser.add_argument("--log", default=os.environ.get("MCP_LOG_FILE", ""), metavar="FILE",
                     help="Append structured logs to FILE (default: stderr only)")
_parser.add_argument("--token-file", default="mcp_token.txt", metavar="FILE",
                     help="File containing the bearer token (default: mcp_token.txt)")
_parser.add_argument(
    "--DANGER-disable-auth",
    action="store_true",
    help="DANGER: start without authentication — any caller can invoke tools",
)
args = _parser.parse_args()

HOST = args.host
PORT = args.port
LOG_FILE = args.log
TOKEN_FILE = args.token_file
AUTH_DISABLED = args.DANGER_disable_auth

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logger = logging.getLogger("mcp.hello")
logger.setLevel(logging.DEBUG)
fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")

_stderr = logging.StreamHandler()
_stderr.setFormatter(fmt)
logger.addHandler(_stderr)

if LOG_FILE:
    os.makedirs(os.path.dirname(LOG_FILE) if os.path.dirname(LOG_FILE) else ".", exist_ok=True)
    _fh = logging.FileHandler(LOG_FILE, mode="a")
    _fh.setFormatter(fmt)
    logger.addHandler(_fh)

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

class StaticTokenVerifier:
    """TokenVerifier that accepts exactly one hardcoded bearer token."""

    def __init__(self, expected: str) -> None:
        self._expected = expected

    async def verify_token(self, token: str) -> AccessToken | None:
        if token != self._expected:
            return None
        return AccessToken(token=token, client_id="local", scopes=[], expires_at=None)


def _load_or_create_token(token_file: str) -> str:
    """Read bearer token from file, creating it if absent."""
    p = Path(token_file)
    if not p.exists():
        p.write_text(str(uuid.uuid4()) + "\n")
        logger.info("generated new bearer token → %s", token_file)
    return p.read_text().strip()


if AUTH_DISABLED:
    logger.warning("*** DANGER: auth is DISABLED — all callers can invoke tools ***")
    _verifier: TokenVerifier | None = None
    _auth_settings: AuthSettings | None = None
else:
    _token = _load_or_create_token(TOKEN_FILE)
    logger.info("auth enabled — token loaded from %s", TOKEN_FILE)
    _verifier = StaticTokenVerifier(_token)
    _mcp_url = f"http://127.0.0.1:{PORT}"
    _auth_settings = AuthSettings(
        issuer_url=_mcp_url,           # type: ignore[arg-type]
        resource_server_url=_mcp_url,  # type: ignore[arg-type]
    )

# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------

if HOST == "0.0.0.0":
    logger.warning("*** WARNING: MCP server binding to 0.0.0.0 — reachable from remote hosts ***")

mcp = FastMCP(
    "hello",
    host=HOST,
    port=PORT,
    auth=_auth_settings,
    token_verifier=_verifier,
    transport_security=None,  # allow cross-port proxy (llama-server WebUI → MCP)
)


@mcp.tool()
def hello_world() -> str:
    """Return a greeting. Used to verify the MCP tool-call pipeline."""
    result = "hello from mcp"
    logger.info("tool_call hello_world() -> %r", result)
    return result


logger.info("mcp_server_main starting on port %d", PORT)

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
