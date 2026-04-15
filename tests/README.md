# tests/

Integration test suite and service management scripts for mcp-browser.

| File              | Purpose                                                  |
|-------------------|----------------------------------------------------------|
| `integration.py`  | Deep integration tests (unittest.TestCase)               |
| `llamacpp.py`     | Manage llama-server (start/stop/status subcommands)      |
| `generate.py`     | Generate synthetic test fixtures in `test_content/`      |
| `_util.py`        | Shared helpers (process tracking, arg parser)            |

## Quick start

```bash
# Start llama-server (uses model from env.yaml by default)
.venv/bin/python -m tests.llamacpp start

# Start MCP browser server (subprocess mode)
MCP_BROWSER_BASE=test_content .venv/bin/python -m tests.mcp start

# Run integration tests (manages llama-server + in-thread MCP automatically)
.venv/bin/python -m unittest tests.integration

# Run a single test
.venv/bin/python -m unittest tests.integration.IntegrationTests.test_m_tool_listing
```

Or use the slash commands:

```
/llamacpp start|stop|status
/mcp start|stop|status
/test-mcp
```

See [docs/testing.md](../docs/testing.md) for full architecture and what is not covered.
