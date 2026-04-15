# run/

Runtime artefacts — written by scripts, ignored by git.

| File | Written by | Contents |
|------|-----------|---------|
| `llamacpp.pid` | `test_script/start_llamacpp.py` | PID of the running llama-server process |
| `mcp.pid` | `test_script/start_mcp.py` | PID of the running MCP server process |
| `llamacpp.log` | `test_script/start_llamacpp.py` | llama-server stdout + stderr |
| `mcp.log` | `test_script/start_mcp.py` + server code | MCP server output + structured tool-call log |
| `webui_config.json` | `test_script/start_llamacpp.py` | Generated WebUI settings injected at startup |

## Checking what's running

```bash
# Is llama-server alive?
kill -0 $(cat run/llamacpp.pid) 2>/dev/null && echo running || echo stopped

# Is MCP server alive?
kill -0 $(cat run/mcp.pid) 2>/dev/null && echo running || echo stopped

# Tail MCP tool-call log
tail -f run/mcp.log
```
