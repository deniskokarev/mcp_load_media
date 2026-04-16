"""MCP Browser server — browser_find + browser_read tools.

Usage (from repo root):
    PYTHONPATH=src .venv/bin/python -m dkv.mcp [options]

Key flags:
    --base-dir DIR       Root directory exposed to tools (default: $MCP_BROWSER_BASE or $HOME)
    --text-only          Exclude images
    --port PORT          Listen port (default: 9090)
    --DANGER-disable-auth

Programmatic use:
    from dkv.mcp import build_mcp
    mcp = build_mcp(base_dir="/some/dir", auth_disabled=True)
    app = mcp.streamable_http_app()   # ASGI app for uvicorn
"""
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from pydantic import AnyHttpUrl

from . import config as cfg
from .config import MAX_IMAGE_SIDE, MAX_OUTPUT_BYTES, build_parser
from .content import read_image, read_pdf, read_text
from .fs import find_files, safe_resolve
from .mime_detect import detect_mime, mime_category

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n} {unit}"
        n //= 1024
    return f"{n} TB"


def _human_age(mtime: float) -> str:
    import time
    age = time.time() - mtime
    if age < 60:
        return "just now"
    if age < 3600:
        return f"{int(age // 60)}m ago"
    if age < 86400:
        return f"{int(age // 3600)}h ago"
    if age < 7 * 86400:
        return f"{int(age // 86400)}d ago"
    dt = datetime.fromtimestamp(mtime, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d")


def _type_label(fi) -> str:
    mime = fi.mime or "unknown"
    if mime == "application/pdf":
        return "PDF"
    if mime.startswith("image/"):
        return mime.split("/")[1].upper()
    if mime.startswith("text/"):
        sub = mime.split("/")[1]
        return sub if sub != "plain" else "text"
    return mime


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

class _StaticVerifier:
    def __init__(self, token: str) -> None:
        self._token = token

    async def verify_token(self, token: str) -> AccessToken | None:
        if token != self._token:
            return None
        return AccessToken(token=token, client_id="local", scopes=[], expires_at=None)


def _load_or_create_token(path: str) -> str:
    p = Path(path)
    if not p.exists():
        p.write_text(str(uuid.uuid4()) + "\n")
        logging.getLogger("mcp.browser").info("generated bearer token → %s", path)
    return p.read_text().strip()


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def build_mcp(
    host: str = "127.0.0.1",
    port: int = 9090,
    base_dir: Path | str = Path.home(),
    text_only: bool = False,
    max_output_bytes: int = MAX_OUTPUT_BYTES,
    max_image_side: int = MAX_IMAGE_SIDE,
    token: str | None = None,
    token_file: str = "mcp_token.txt",
    auth_disabled: bool = False,
) -> FastMCP:
    """Create and return a configured FastMCP instance.

    Call ``mcp.run(transport="streamable-http")`` or
    ``uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(), ...))`` to serve.

    Pass ``token`` to use a specific bearer token without touching the filesystem.
    When ``token`` is None, the token is read from (or created in) ``token_file``.
    """
    logger = logging.getLogger("mcp.browser")
    resolved_base = Path(base_dir).resolve()

    if auth_disabled:
        logger.warning("*** DANGER: auth DISABLED ***")
        verifier: TokenVerifier | None = None
        auth_settings: AuthSettings | None = None
    else:
        if token is None:
            token = _load_or_create_token(token_file)
            logger.info("auth enabled — token loaded from %s", token_file)
        else:
            logger.info("auth enabled — token provided by caller")
        verifier = _StaticVerifier(token)
        _mcp_url = f"http://127.0.0.1:{port}"
        auth_settings = AuthSettings(
            issuer_url=AnyHttpUrl(_mcp_url),
            resource_server_url=AnyHttpUrl(_mcp_url),
        )

    if host == "0.0.0.0":
        logger.warning("*** binding to 0.0.0.0 — reachable from remote hosts ***")

    mcp = FastMCP(
        "mcp_browser",
        host=host,
        port=port,
        auth=auth_settings,
        token_verifier=verifier,
        transport_security=None,
        # ----------------------------------------------------------------
        # json_response=True switches FastMCP from SSE to plain JSON
        # responses. The SSE path (default) has a bug: sse_stream_reader is
        # created as a local in _handle_post_request and passed to
        # EventSourceResponse, which never calls aclose() on it. Every POST
        # request leaks one MemoryObjectReceiveStream, causing a flood of
        # ResourceWarning: Unclosed <MemoryObjectReceiveStream> from anyio's
        # __del__. JSON mode avoids that code path entirely.
        # See docs/fastmcp_memory_leak.md for the full analysis.
        # ----------------------------------------------------------------
        json_response=True,
    )

    logger.info("base_dir=%s  text_only=%s  max_output=%d  max_side=%d",
                resolved_base, text_only, max_output_bytes, max_image_side)

    # Alias to avoid being shadowed by the browser_read tool parameter
    _default_side = max_image_side

    # -----------------------------------------------------------------------
    # Tool: browser_find
    # -----------------------------------------------------------------------

    @mcp.tool()
    def browser_find(
        path: str = "",
        types: str = "all",
        name: str = "*",
        newer_than: str = "",
        older_than: str = "",
        min_size: str = "",
        max_size: str = "",
        show_problems: bool = False,
    ) -> str:
        """Find files under a directory.

        Args:
            path: Subdirectory to search (relative to base_dir, or empty for base_dir).
            types: Filter by category — "text", "image", or "all".
            name: Glob pattern for filename, e.g. "*.py", "report*".
            newer_than: Max age, e.g. "2h", "3d", "1w".
            older_than: Min age, e.g. "2h", "3d", "1w".
            min_size: Minimum file size, e.g. "10k", "2m".
            max_size: Maximum file size, e.g. "10k", "2m".
            show_problems: If true, return excluded files instead of loadable ones.

        Returns a markdown table. Always repeat the file list (number, name, type, size)
        in your reply so the user can see it, then ask which number to load.
        """
        try:
            search_dir = safe_resolve(path or ".", resolved_base) if path else resolved_base
        except ValueError as e:
            return f"Error: {e}"

        if not search_dir.is_dir():
            return f"Error: {search_dir!r} is not a directory"

        try:
            result = find_files(
                search_dir,
                types=types,
                name=name,
                newer_than=newer_than or None,
                older_than=older_than or None,
                min_size=min_size or None,
                max_size=max_size or None,
                text_only=text_only,
            )
        except ValueError as e:
            return f"Error: {e}"

        logger.info("browser_find path=%r types=%r name=%r → %d loadable %d excluded",
                    str(search_dir), types, name, len(result.loadable), len(result.excluded))

        lines: list[str] = []

        if show_problems:
            rows = result.excluded[:cfg.BAD_N]
            if not rows:
                lines.append("No excluded files.")
            else:
                lines.append("| # | File | MIME | Size | Problem |")
                lines.append("|---|------|------|------|---------|")
                for i, fi in enumerate(rows, 1):
                    rel = fi.path.relative_to(resolved_base)
                    problem = "unsupported type" if fi.category == "unsupported" else "text-only mode"
                    lines.append(
                        f"| {i} | {rel} | {fi.mime or 'unknown'} | {_human_size(fi.size)} | {problem} |"
                    )
                total_ex = len(result.excluded)
                if total_ex > cfg.BAD_N:
                    lines.append(f"\nShowing top {cfg.BAD_N} of {total_ex} excluded files.")
                else:
                    lines.append(f"\n{total_ex} excluded file(s).")
        else:
            rows = result.loadable[:cfg.TOP_N]
            if not rows:
                ex = len(result.excluded)
                msg = "No loadable files found."
                if ex:
                    msg += f" ({ex} file(s) excluded — reply 0 to inspect)"
                lines.append(msg)
            else:
                lines.append("| # | File | Type | Size | Modified | Note |")
                lines.append("|---|------|------|------|----------|------|")
                for i, fi in enumerate(rows, 1):
                    rel  = fi.path.relative_to(resolved_base)
                    note = ""
                    if fi.category == "image":
                        from PIL import Image as PilImage
                        # noinspection PyBroadException
                        try:
                            with PilImage.open(fi.path) as im:
                                w, h = im.size
                            if max(w, h) > max_image_side:
                                note = f"↓ resized to {max_image_side}px on load"
                        except Exception:  # PIL raises many error types for corrupted images
                            pass
                    lines.append(
                        f"| {i} | {rel} | {_type_label(fi)} | {_human_size(fi.size)} "
                        f"| {_human_age(fi.mtime)} | {note} |"
                    )

                total_load = len(result.loadable)
                total_ex   = len(result.excluded)
                summary = f"\n{total_load} file(s) matched"
                if total_ex:
                    summary += f" · {total_ex} excluded (unsupported type)"
                lines.append(summary)
                lines.append("Reply 1–3 to load · 0 to inspect excluded files")

        return "\n".join(lines)

    # -----------------------------------------------------------------------
    # Tool: browser_read
    # -----------------------------------------------------------------------

    @mcp.tool()
    def browser_read(
        path: str,
        max_image_side: int = 0,
    ) -> Any:
        """Load a single file into context.

        Args:
            path: Path from a browser_find result (relative to base_dir).
            max_image_side: Override max pixel dimension for images (0 = use default).

        Returns text content or an image.
        """
        side = max_image_side if max_image_side > 0 else _default_side

        try:
            fpath = safe_resolve(path, resolved_base)
        except ValueError as e:
            return f"Error: {e}"

        if not fpath.exists():
            return f"Error: file not found: {path!r}"
        if not fpath.is_file():
            return f"Error: not a file: {path!r}"

        mime = detect_mime(fpath)
        cat  = mime_category(mime)

        logger.info("browser_read path=%r mime=%s cat=%s", str(fpath), mime, cat)

        if text_only and cat == "image":
            return "Error: image files are disabled (--text-only mode)"

        if cat == "unsupported":
            return f"Error: unsupported file type ({mime or 'unknown'})"

        try:
            if cat == "image":
                return read_image(fpath, side)

            if mime == "application/pdf":
                return read_pdf(fpath, max_output_bytes)
            return read_text(fpath, max_output_bytes)

        except Exception as e:
            logger.exception("browser_read error for %s", fpath)
            return f"Error reading file: {e}"

    return mcp


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    args = build_parser().parse_args()

    # Logging
    logger = logging.getLogger("mcp.browser")
    logger.setLevel(logging.DEBUG)
    _fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    _sh = logging.StreamHandler()
    _sh.setFormatter(_fmt)
    logger.addHandler(_sh)

    if args.log:
        os.makedirs(os.path.dirname(args.log) if os.path.dirname(args.log) else ".", exist_ok=True)
        _fh = logging.FileHandler(args.log, mode="a")
        _fh.setFormatter(_fmt)
        logger.addHandler(_fh)

    mcp = build_mcp(
        host=args.host,
        port=args.port,
        base_dir=args.base_dir,
        text_only=args.text_only,
        max_output_bytes=args.max_output_bytes,
        max_image_side=args.max_image_side,
        token_file=args.token_file,
        auth_disabled=args.DANGER_disable_auth,
    )

    logger.info("mcp_browser server starting on %s:%d  base_dir=%s",
                args.host, args.port, Path(args.base_dir).resolve())
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
