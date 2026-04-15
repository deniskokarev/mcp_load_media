# test_script/

Scripts for starting and testing the MCP server pipeline.

| File            | Purpose                                                  |
|-----------------|----------------------------------------------------------|
| `llamacpp.py`   | Manage llama-server (start/stop/status subcommands)      |
| `mcp.py`        | Manage the MCP browser server (start/stop/status)        |
| `test_mcp.py`   | End-to-end test: verifies the full tool-call pipeline    |
| `generate.py`   | Generate synthetic test fixtures in `test_content/`      |
| `_util.py`      | Shared helpers (process tracking, arg parser)            |

## Quick start

```bash
# Start llama-server (uses model from env.yaml by default)
.venv/bin/python -m test_script.llamacpp start

# Start MCP browser server
MCP_BROWSER_BASE=test_content .venv/bin/python -m test_script.mcp start

# Run end-to-end test (starts/stops its own MCP server)
.venv/bin/python test_script/test_mcp.py
```

Or use the slash commands:

```
/llamacpp start|stop|status
/mcp start|stop|status
/test-mcp
```

See [docs/testing.md](../docs/testing.md) for full architecture and what is not covered.
