"""
Manage the llama-server process for integration tests.

Logs → run/llamacpp.log   PID → run/llamacpp.pid
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import yaml


def kill_tracked(pid_file: Path, label: str, timeout: float = 10.0) -> None:
    """Send SIGTERM to the PID in pid_file; SIGKILL if it doesn't exit in time."""
    if not pid_file.exists():
        return
    pid = int(pid_file.read_text().strip())
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        pid_file.unlink()
        return
    print(f"Stopping {label} (PID {pid})...")
    os.kill(pid, signal.SIGTERM)
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.3)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            pid_file.unlink()
            return
    # SIGTERM ignored — force kill
    try:
        os.kill(pid, signal.SIGKILL)
        time.sleep(0.5)
    except ProcessLookupError:
        pass
    pid_file.unlink(missing_ok=True)

PROJECT_ROOT = Path(__file__).parent.parent
RUN_DIR      = PROJECT_ROOT / "run"
PID_FILE     = RUN_DIR / "llamacpp.pid"
LOG_FILE     = RUN_DIR / "llamacpp.log"

DEFAULT_ENV  = str(PROJECT_ROOT / "env.yaml")

_proc: subprocess.Popen | None = None  # kept alive to suppress ResourceWarning on GC

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def _load(env_file: str) -> dict:
    env_cfg = yaml.safe_load(Path(env_file).read_text())
    srv     = env_cfg.get("server", {})
    mdl     = env_cfg.get("models", {})
    return dict(
        exe         = Path(srv.get("exe", "~/bin/llamacpp.sh")).expanduser(),
        srv_port    = str(srv.get("port", 8080)),
        ctx_size    = srv.get("ctx_size"),
        models_dir  = Path(mdl.get("dir", "~/shared/models")).expanduser(),
        model_name  = mdl.get("default", ""),
        mmproj_name = mdl.get("mmproj", ""),
    )

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def do_stop() -> None:
    global _proc
    if not PID_FILE.exists():
        print("No PID file — nothing to stop.")
        return
    kill_tracked(PID_FILE, "llama-server")
    if _proc is not None:
        _proc.wait(timeout=5)
        _proc = None
    print("Stopped.")


def do_start(env_file: str = DEFAULT_ENV) -> None:
    import httpx
    cfg = _load(env_file)

    model           = cfg["models_dir"] / cfg["model_name"]
    mmproj: Path | None = cfg["models_dir"] / cfg["mmproj_name"] if cfg["mmproj_name"] else None

    if not model.exists():
        sys.exit(f"ERROR: model not found: {model}")
    if mmproj is not None and not mmproj.exists():
        print(f"WARNING: mmproj not found: {mmproj} — skipping vision support")
        mmproj = None

    kill_tracked(PID_FILE, "llama-server")

    cmd = [
        str(cfg["exe"]),
        "--jinja",
        "--webui-mcp-proxy",
        "--log-verbose",
        "-m", str(model),
        "--host", "127.0.0.1",
        "--port", cfg["srv_port"],
    ]
    if cfg["ctx_size"] is not None:
        cmd += ["--ctx-size", str(cfg["ctx_size"])]
    if mmproj:
        cmd += ["--mmproj", str(mmproj)]

    print(f"Model:   {model}")
    print(f"Logs:    {LOG_FILE}")

    with open(LOG_FILE, "w") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=log)

    global _proc
    _proc = proc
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
