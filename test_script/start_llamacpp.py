#!/usr/bin/env python3
"""
(Re)start llama-server with MCP server pre-configured via webui-config.

Usage:
    test_script/start_llamacpp.py [--mcp-url URL] [--remote]

Environment:
    LLAMA_MODEL   Model path (default: ~/shared/models/gemma-3-12b-it-Q6_K.gguf)
    LLAMA_MMPROJ  Multimodal projector path (optional)
    LLAMA_PORT    llama-server port (default: 8080)

Logs → run/llamacpp.log   PID → run/llamacpp.pid
"""
import argparse
import json
import os
import signal
import subprocess
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
RUN_DIR = PROJECT_ROOT / "run"
TOKEN_FILE = PROJECT_ROOT / "mcp_token.txt"
PID_FILE = RUN_DIR / "llamacpp.pid"
LOG_FILE = RUN_DIR / "llamacpp.log"
WEBUI_CONFIG = RUN_DIR / "webui_config.json"

parser = argparse.ArgumentParser(description="Start llama-server with MCP pre-configured")
parser.add_argument("--mcp-url", default="http://127.0.0.1:9090/sse", metavar="URL",
                    help="MCP SSE endpoint (default: http://127.0.0.1:9090/sse)")
parser.add_argument("--remote", action="store_true",
                    help="Bind to 0.0.0.0 instead of 127.0.0.1 (allows remote connections)")
args = parser.parse_args()

host = "0.0.0.0" if args.remote else "127.0.0.1"
model = Path(os.environ.get("LLAMA_MODEL",
             "~/shared/models/gemma-3-12b-it-Q6_K.gguf")).expanduser()
mmproj = os.environ.get("LLAMA_MMPROJ", "")
port = os.environ.get("LLAMA_PORT", "8080")
exe = Path("~/bin/llamacpp.sh").expanduser()

RUN_DIR.mkdir(exist_ok=True)

if args.remote:
    print("WARNING: binding to 0.0.0.0 — llama-server reachable from remote hosts")

# Kill existing instance
if PID_FILE.exists():
    old_pid = int(PID_FILE.read_text().strip())
    try:
        os.kill(old_pid, 0)
        print(f"Stopping existing llama-server (PID {old_pid})...")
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

# Write webui_config.json — mcpServers is a JSON-stringified array (llama.cpp WebUI format).
# The headers value is itself a JSON-stringified object (parsed by the WebUI JS store).
entry: dict = {"url": args.mcp_url, "name": "browser", "enabled": True, "useProxy": True}
if TOKEN_FILE.exists():
    token = TOKEN_FILE.read_text().strip()
    entry["headers"] = json.dumps({"Authorization": f"Bearer {token}"})
WEBUI_CONFIG.write_text(json.dumps({"mcpServers": json.dumps([entry])}, indent=2))

cmd = [
    str(exe),
    "--jinja",
    "--webui-mcp-proxy",
    "--webui-config-file", str(WEBUI_CONFIG),
    "-m", str(model),
    "--host", host,
    "--port", port,
]
if mmproj:
    cmd += ["--mmproj", mmproj]

print(f"Model:   {model}")
print(f"MCP URL: {args.mcp_url}")
print(f"Logs:    {LOG_FILE}")

with open(LOG_FILE, "w") as log:
    proc = subprocess.Popen(cmd, stdout=log, stderr=log)

PID_FILE.write_text(str(proc.pid))
print(f"llama-server started — PID {proc.pid}")
