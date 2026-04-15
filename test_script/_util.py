"""Shared utilities for test_script management modules."""
import argparse
import os
import signal
import time
from pathlib import Path

DEFAULT_ENV = str(Path(__file__).parent.parent / "env.yaml")


def build_arg_parser(description: str) -> argparse.ArgumentParser:
    """Return a pre-configured ArgumentParser for start/stop/status scripts."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("action", choices=["start", "stop", "status"])
    parser.add_argument("--env", default=DEFAULT_ENV, metavar="FILE")
    parser.add_argument("--remote", action="store_true")
    return parser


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
