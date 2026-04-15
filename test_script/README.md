# test_script/

Scripts for starting and testing the MCP server pipeline.

| File | Purpose |
|------|---------|
| `start_llamacpp.py` | Start llama-server with `--jinja`, MCP proxy, and pre-seeded WebUI config |
| `start_mcp.py` | Start the MCP server (hello or browser mode) |
| `test_mcp.py` | End-to-end test: verifies the full tool-call pipeline |

## Quick start

```bash
# Start llama-server (uses Qwen_3_4b-Q8_0.gguf by default via env.yaml)
LLAMA_MODEL=~/shared/models/Qwen_3_4b-Q8_0.gguf test_script/start_llamacpp.py

# Run end-to-end test (starts/stops its own MCP server)
.venv/bin/python test_script/test_mcp.py
```

Or use the slash commands:

```
/start-llamacpp [model]
/start-mcp [hello|browser]
/test-mcp
```

See [docs/testing.md](../docs/testing.md) for full architecture and what is not covered.
