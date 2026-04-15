---
name: test-mcp
description: Run the MCP end-to-end test. Checks if llama-server and MCP server are running, restarts whichever is needed, runs test_mcp.py, and verifies the structured log entry. Use when asked to run tests, test mcp, or check if everything is working.
---

```bash
.venv/bin/python -m test_script.test_mcp
```

Report `PASS` or the failure + log tail.
