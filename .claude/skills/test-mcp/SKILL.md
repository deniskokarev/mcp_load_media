---
name: test-mcp
description: Run the MCP integration tests. Manages llama-server and in-thread MCP server automatically via setUpClass/tearDownClass. Use when asked to run tests, test mcp, or check if everything is working.
---

```bash
PYTHONPATH=src .venv/bin/python -m unittest tests.integration 2>&1
```

Report `PASS` or the failure + log tail.
