"""Shared utilities for test management modules."""
import os
import signal
import time
from pathlib import Path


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
