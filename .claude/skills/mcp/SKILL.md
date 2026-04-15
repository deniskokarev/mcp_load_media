---
name: mcp
description: Manage the MCP browser server (start, stop, status). Use when asked to start/restart/stop the MCP server or check if it's running.
argument-hint: [start|stop|status]
---

```bash
.venv/bin/python -m test_script.mcp {start,stop,status}
```

Pass `--remote` to `start` only when remote access is explicitly requested.
