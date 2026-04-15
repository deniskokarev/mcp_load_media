"""CLI configuration and constants for mcp_browser.

Import this module after argument parsing is complete.
Constants are exposed as module-level names so other modules can import them.
"""
import argparse
import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

MAX_OUTPUT_BYTES: int = 32 * 1024   # 32 KB of extracted text
MAX_IMAGE_SIDE:   int = 1280        # px — longer side before encoding
TOP_N:            int = 3           # rows in browser_find normal output
BAD_N:            int = 5           # rows in browser_find problems output

# ---------------------------------------------------------------------------
# Argument parser (shared between server.py and mcp_server_main.py)
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="MCP Browser server")
    p.add_argument(
        "--host", default="127.0.0.1",
        help="Bind address (default: 127.0.0.1)",
    )
    p.add_argument(
        "--port", type=int,
        default=int(os.environ.get("MCP_PORT", "9090")),
    )
    p.add_argument(
        "--log", default=os.environ.get("MCP_LOG_FILE", ""), metavar="FILE",
        help="Append structured logs to FILE (default: stderr only)",
    )
    p.add_argument(
        "--token-file", default="mcp_token.txt", metavar="FILE",
        help="File containing the bearer token (default: mcp_token.txt)",
    )
    p.add_argument(
        "--DANGER-disable-auth", action="store_true",
        help="DANGER: start without authentication",
    )
    p.add_argument(
        "--base-dir",
        default=os.environ.get("MCP_BROWSER_BASE", str(Path.home())),
        metavar="DIR",
        help="Root directory exposed to the browser tools (default: $MCP_BROWSER_BASE or $HOME)",
    )
    p.add_argument(
        "--text-only", action="store_true",
        help="Exclude images; serve text and PDF only",
    )
    p.add_argument(
        "--max-output-bytes", type=int, default=MAX_OUTPUT_BYTES,
        metavar="N",
        help=f"Max extracted text bytes returned (default: {MAX_OUTPUT_BYTES})",
    )
    p.add_argument(
        "--max-image-side", type=int, default=MAX_IMAGE_SIDE,
        metavar="PX",
        help=f"Max image dimension before encoding (default: {MAX_IMAGE_SIDE})",
    )
    return p
