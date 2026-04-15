#!/usr/bin/env python3
"""
Manage the llama-server process.

Usage:
    .venv/bin/python test_script/llamacpp.py [--env ENV] {start,stop,status}

  start   — (re)start llama-server; kills any tracked instance first
  stop    — stop the tracked instance
  status  — assert server is up and cors-proxy is available (exits non-zero if not)

Options:
  --env FILE   Path to env.yaml (default: env.yaml)
  --remote     Bind to server.host from env.yaml instead of 127.0.0.1

Logs → run/llamacpp.log   PID → run/llamacpp.pid
"""
import json
import subprocess
import sys
import time
from pathlib import Path

import yaml

from ._util import build_arg_parser, kill_tracked

PROJECT_ROOT = Path(__file__).parent.parent
RUN_DIR      = PROJECT_ROOT / "run"
TOKEN_FILE   = PROJECT_ROOT / "mcp_token.txt"
PID_FILE     = RUN_DIR / "llamacpp.pid"
LOG_FILE     = RUN_DIR / "llamacpp.log"
WEBUI_CONFIG = RUN_DIR / "webui_config.json"

DEFAULT_ENV  = str(PROJECT_ROOT / "env.yaml")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def _load(env_file: str, remote: bool = False) -> dict:
    env_cfg = yaml.safe_load(Path(env_file).read_text())
    srv     = env_cfg.get("server", {})
    mdl     = env_cfg.get("models", {})
    mcp_cfg = env_cfg.get("mcp", {})
    mcp_port = mcp_cfg.get("port", 9090)
    return dict(
        exe         = Path(srv.get("exe", "~/bin/llamacpp.sh")).expanduser(),
        srv_host    = srv.get("host", "0.0.0.0") if remote else "127.0.0.1",
        srv_port    = str(srv.get("port", 8080)),
        ctx_size    = srv.get("ctx_size"),
        models_dir  = Path(mdl.get("dir", "~/shared/models")).expanduser(),
        model_name  = mdl.get("default", ""),
        mmproj_name = mdl.get("mmproj", ""),
        mcp_url     = f"http://127.0.0.1:{mcp_port}/mcp",
    )

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def do_stop() -> None:
    if not PID_FILE.exists():
        print("No PID file — nothing to stop.")
        return
    kill_tracked(PID_FILE, "llama-server")
    print("Stopped.")


def do_status(env_file: str = DEFAULT_ENV) -> None:
    import httpx
    cfg = _load(env_file)
    url = f"http://127.0.0.1:{cfg['srv_port']}/health"
    try:
        r = httpx.get(url, timeout=3)
        if r.json().get("status") == "ok":
            print(f"status: up — {r.json()}")
            probe = httpx.post(
                f"http://127.0.0.1:{cfg['srv_port']}/cors-proxy?url=http://127.0.0.1:1/",
                content="{}", headers={"Content-Type": "application/json"}, timeout=3,
            )
            if probe.status_code == 404:
                sys.exit("ERROR: /cors-proxy not found — restart with --webui-mcp-proxy flag")
            return
        sys.exit(f"ERROR: llama-server unhealthy: {r.json()}")
    except httpx.ConnectError:
        sys.exit(f"ERROR: llama-server not reachable at {url}")


def do_start(env_file: str = DEFAULT_ENV, remote: bool = False) -> None:
    import httpx
    cfg = _load(env_file, remote)

    if remote:
        print(f"WARNING: binding to {cfg['srv_host']} — llama-server reachable from remote hosts")

    model           = cfg["models_dir"] / cfg["model_name"]
    mmproj: Path | None = cfg["models_dir"] / cfg["mmproj_name"] if cfg["mmproj_name"] else None

    if not model.exists():
        sys.exit(f"ERROR: model not found: {model}")
    if mmproj is not None and not mmproj.exists():
        print(f"WARNING: mmproj not found: {mmproj} — skipping vision support")
        mmproj = None

    kill_tracked(PID_FILE, "llama-server")

    entry: dict = {"url": cfg["mcp_url"], "name": "browser", "enabled": True, "useProxy": True}
    if TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text().strip()
        entry["headers"] = json.dumps({"Authorization": f"Bearer {token}"})
    WEBUI_CONFIG.write_text(json.dumps({"mcpServers": json.dumps([entry])}, indent=2))

    cmd = [
        str(cfg["exe"]),
        "--jinja",
        "--webui-mcp-proxy",
        "--webui-config-file", str(WEBUI_CONFIG),
        "--log-verbose",
        "-m", str(model),
        "--host", cfg["srv_host"],
        "--port", cfg["srv_port"],
    ]
    if cfg["ctx_size"] is not None:
        cmd += ["--ctx-size", str(cfg["ctx_size"])]
    if mmproj:
        cmd += ["--mmproj", str(mmproj)]

    print(f"Model:   {model}")
    print(f"MCP URL: {cfg['mcp_url']}")
    if cfg["ctx_size"] is not None:
        print(f"Ctx:     {cfg['ctx_size']}")
    print(f"Logs:    {LOG_FILE}")

    with open(LOG_FILE, "w") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=log)

    PID_FILE.write_text(str(proc.pid))
    print(f"llama-server started — PID {proc.pid}, waiting for /health...")

    health_url = f"http://127.0.0.1:{cfg['srv_port']}/health"
    deadline = time.time() + 120
    while time.time() < deadline:
        try:
            r = httpx.get(health_url, timeout=2)
            if r.json().get("status") == "ok":
                print(f"ready — {r.json()}")
                return
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError):
            pass
        if proc.poll() is not None:
            sys.exit(f"ERROR: llama-server exited early (code {proc.returncode}) — see {LOG_FILE}")
        time.sleep(1)
    sys.exit(f"ERROR: llama-server not ready after 120s — see {LOG_FILE}")

# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    RUN_DIR.mkdir(exist_ok=True)
    args = build_arg_parser("Manage llama-server").parse_args()

    if args.action == "stop":
        do_stop()
    elif args.action == "status":
        do_status(args.env)
    else:
        do_start(args.env, args.remote)


if __name__ == "__main__":
    main()
