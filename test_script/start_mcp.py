#!/usr/bin/env python3
"""
(Re)start the MCP server.

Usage:
    test_script/start_mcp.py [hello|browser] [--remote] [--DANGER-disable-auth]

Mode defaults to "hello". Use "browser" for Phase 2 server.py.

Logs → run/mcp.log   PID → run/mcp.pid
"""
import argparse
import os
import signal
import subprocess
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
RUN_DIR = PROJECT_ROOT / "run"
VENV_PYTHON = PROJECT_ROOT / ".venv/bin/python"
TOKEN_FILE = PROJECT_ROOT / "mcp_token.txt"
PID_FILE = RUN_DIR / "mcp.pid"
LOG_FILE = RUN_DIR / "mcp.log"

SERVERS = {
    "hello": PROJECT_ROOT / "mcp_server_main.py",
    "browser": PROJECT_ROOT / "server.py",
}

parser = argparse.ArgumentParser(description="Start the MCP server")
parser.add_argument("mode", nargs="?", default="hello", choices=["hello", "browser"],
                    help="Server mode (default: hello)")
parser.add_argument("--remote", action="store_true",
                    help="Bind to 0.0.0.0 instead of 127.0.0.1 (allows remote connections)")
parser.add_argument("--DANGER-disable-auth", action="store_true", dest="disable_auth",
                    help="Start without auth — any caller can invoke tools")
args = parser.parse_args()

host = "0.0.0.0" if args.remote else "127.0.0.1"
port = os.environ.get("MCP_PORT", "9090")
server = SERVERS[args.mode]

RUN_DIR.mkdir(exist_ok=True)

if args.remote:
    print("WARNING: binding to 0.0.0.0 — MCP server reachable from remote hosts")

# Kill existing instance
if PID_FILE.exists():
    old_pid = int(PID_FILE.read_text().strip())
    try:
        os.kill(old_pid, 0)
        print(f"Stopping existing MCP server (PID {old_pid})...")
        os.kill(old_pid, signal.SIGTERM)
        for _ in range(20):
            time.sleep(0.5)
            try:
                os.kill(old_pid, 0)
            except ProcessLookupError:
                break
    except ProcessLookupError:
        pass
    PID_FILE.unlink()

cmd = [
    str(VENV_PYTHON), str(server),
    "--host", host,
    "--port", port,
    "--log", str(LOG_FILE),
    "--token-file", str(TOKEN_FILE),
]
if args.disable_auth:
    cmd.append("--DANGER-disable-auth")

print(f"Server:  {server}")
print(f"Port:    {port}")
print(f"Logs:    {LOG_FILE}")

with open(LOG_FILE, "a") as log:
    proc = subprocess.Popen(cmd, stdout=log, stderr=log)

PID_FILE.write_text(str(proc.pid))
print(f"MCP server started — PID {proc.pid}")
