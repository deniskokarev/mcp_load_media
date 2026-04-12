# MCP Browser — Environment

## Starting llama.cpp

```bash
~/bin/llamacpp.sh --webui-mcp-proxy -m ~/shared/models/gemma-3-12b-it-Q6_K.gguf --mmproj ~/shared/models/mmproj-gemma3-F16.gguf --host 0.0.0.0 --port 8080
```

- `--webui-mcp-proxy` — enables MCP tool support in the WebUI
- `-m` — Gemma 3 12B Q6_K (chat model)
- `--mmproj` — multimodal projector for vision (required for image tool results to be passed back to the model)
- `--host 0.0.0.0` — bind on all interfaces
- `--port 8080` — WebUI available at http://localhost:8080

## Working directory

Images for testing: `~/Downloads/docs`

Set `MCP_BROWSER_BASE=~/Downloads/docs` when running the MCP server.
