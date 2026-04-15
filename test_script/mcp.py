#!/usr/bin/env python3
"""
Manage the MCP browser server.

Usage:
    .venv/bin/python test_script/mcp.py [--env ENV] {start,stop,status}

  start   — (re)start dkv.mcp; kills any tracked instance first
  stop    — stop the tracked instance
  status  — print whether the server is running

Options:
  --env FILE   Path to env.yaml (default: env.yaml)
  --remote     Bind to 0.0.0.0 instead of 127.0.0.1

Logs → run/mcp.log   PID → run/mcp.pid
"""
import subprocess
import sys
import time
from pathlib import Path

import yaml

from ._util import build_arg_parser, kill_tracked

PROJECT_ROOT = Path(__file__).parent.parent
SRC_DIR      = PROJECT_ROOT / "src"
RUN_DIR      = PROJECT_ROOT / "run"
VENV_PYTHON  = PROJECT_ROOT / ".venv/bin/python"
TOKEN_FILE   = PROJECT_ROOT / "mcp_token.txt"
PID_FILE     = RUN_DIR / "mcp.pid"
LOG_FILE     = RUN_DIR / "mcp.log"

DEFAULT_ENV  = str(PROJECT_ROOT / "env.yaml")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def _load(env_file: str, remote: bool = False) -> dict:
    env_cfg = yaml.safe_load(Path(env_file).read_text())
    mcp_cfg = env_cfg.get("mcp", {})
    raw_root = mcp_cfg.get("doc_root", str(Path.home()))
    doc_root = (PROJECT_ROOT / raw_root).resolve() \
               if not Path(raw_root).expanduser().is_absolute() \
               else Path(raw_root).expanduser()
    return dict(
        port     = str(mcp_cfg.get("port", 9090)),
        host     = "0.0.0.0" if remote else "127.0.0.1",
        doc_root = doc_root,
    )

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def do_stop() -> None:
    if not PID_FILE.exists():
        print("No PID file — nothing to stop.")
        return
    kill_tracked(PID_FILE, "MCP server")
    print("Stopped.")


def do_status(env_file: str = DEFAULT_ENV) -> None:
    import os
    import httpx
    cfg = _load(env_file)
    if not PID_FILE.exists():
        print("status: no PID file")
        return
    pid = int(PID_FILE.read_text().strip())
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        print(f"status: PID {pid} not running (stale PID file)")
        return
    url = f"http://127.0.0.1:{cfg['port']}/mcp"
    try:
        r = httpx.post(url, content="{}", headers={"Content-Type": "application/json"}, timeout=3)
        print(f"status: PID {pid} up — HTTP {r.status_code}")
    except (httpx.TransportError, httpx.HTTPStatusError) as e:
        print(f"status: PID {pid} alive but /mcp failed: {e}")


def do_start(env_file: str = DEFAULT_ENV, remote: bool = False) -> None:
    import httpx
    cfg = _load(env_file, remote)

    if remote:
        print("WARNING: binding to 0.0.0.0 — MCP server reachable from remote hosts")

    kill_tracked(PID_FILE, "MCP server")

    cmd = [
        str(VENV_PYTHON), "-m", "dkv.mcp",
        "--host", cfg["host"],
        "--port", cfg["port"],
        "--log", str(LOG_FILE),
        "--token-file", str(TOKEN_FILE),
        "--base-dir", str(cfg["doc_root"]),
    ]

    import os
    env_vars = {**os.environ, "PYTHONPATH": str(SRC_DIR)}

    print(f"Port:     {cfg['port']}")
    print(f"Base dir: {cfg['doc_root']}")
    print(f"Logs:     {LOG_FILE}")

    with open(LOG_FILE, "a") as log:
        proc = subprocess.Popen(cmd, env=env_vars, stdout=log, stderr=log)

    PID_FILE.write_text(str(proc.pid))
    print(f"MCP server started — PID {proc.pid}, waiting for /mcp...")

    mcp_url = f"http://127.0.0.1:{cfg['port']}/mcp"
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            r = httpx.post(mcp_url, content="{}", headers={"Content-Type": "application/json"}, timeout=2)
            if r.status_code in (200, 401):
                print(f"ready — HTTP {r.status_code}")
                return
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError):
            pass
        if proc.poll() is not None:
            sys.exit(f"ERROR: mcp server exited early (code {proc.returncode}) — see {LOG_FILE}")
        time.sleep(0.3)
    sys.exit(f"ERROR: mcp server not ready after 20s — see {LOG_FILE}")

# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    RUN_DIR.mkdir(exist_ok=True)
    args = build_arg_parser("Manage the MCP browser server").parse_args()

    if args.action == "stop":
        do_stop()
    elif args.action == "status":
        do_status(args.env)
    else:
        do_start(args.env, args.remote)


if __name__ == "__main__":
    main()
