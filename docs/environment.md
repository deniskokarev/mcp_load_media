# MCP Browser — Environment

Concrete values for all settings live in [`env.yaml`](../env.yaml).
Edit that file to match your machine; the values below refer to its keys.

---

## Starting llama.cpp

```bash
{server.exe} --webui-mcp-proxy \
  -m {models.dir}/{models.chat} \
  --mmproj {models.dir}/{models.mmproj} \
  --host {server.host} --port {server.port}
```

Or use the provided wrapper, which also injects the MCP server URL into the WebUI config:

```bash
LLAMA_MODEL={models.dir}/{models.chat_tools} test_script/start_llamacpp.py
```

- `--webui-mcp-proxy` — enables MCP tool support in the WebUI
- `-m` — chat model (see `models.chat` / `models.chat_tools` in env.yaml)
- `--mmproj` — multimodal projector for vision; must match the chat model
- `--host` / `--port` — bind address and port (see `server.host` / `server.port`)

---

## Model compatibility

llama-server must be started with `--jinja` for function/tool calling to work.
The model must produce structured `tool_calls` JSON (OpenAI format).

| Model | Tool calling | Vision | Notes |
|-------|-------------|--------|-------|
| `Qwen_3_4b-Q8_0.gguf` | ✅ works | ❌ no mmproj | Fast iteration — loads in ~6s |
| `Qwen3VL-8B-Instruct-Q8_0.gguf` | ✅ works | ✅ `mmproj-Qwen3VL-8B-Instruct-F16.gguf` | **Recommended for Phase 2** — vision + tool calling confirmed, loads in ~25s |
| `Qwen3-VL-8B-Instruct-Uncensored-V2.Q8_0.gguf` | untested | ✅ `Qwen3-VL-8B-Instruct-Uncensored-V2.mmproj-f16.gguf` | Same architecture as above, likely works |
| `Qwen2.5-VL-7B-Abliterated-Caption-it.Q8_0.gguf` | untested | ✅ `Qwen2.5-VL-7B-Abliterated-Caption-it.mmproj-Q8_0.gguf` | Caption-specialised fine-tune, tool calling uncertain |
| `Qwen2.5-32B-Instruct-*` | ✅ works | ❌ no mmproj | Best text quality, no vision |
| `gemma-3-12b-it-Q6_K.gguf` | ❌ broken | ✅ `mmproj-gemma3-F16.gguf` | Narrates tool calls in text, no tool_calls JSON |
| `Mistral-Small-3.2-24B-*` | untested | ✅ `mmproj-Mistral-Small-3.2-24B-F16.gguf` | Likely works |

**mmproj must match the chat model** — passing a mismatched projector crashes the server.
For tool-only use (no image browsing), omit `--mmproj` entirely.

---

## MCP server

```bash
MCP_PORT={mcp.port} .venv/bin/python mcp_server_main.py   # Phase 0 test server
MCP_PORT={mcp.port} MCP_BROWSER_BASE={mcp.doc_root} .venv/bin/python server.py   # Phase 2
```

---

## Working directory / test images

Images for testing: `{mcp.doc_root}`

Set `MCP_BROWSER_BASE={mcp.doc_root}` when running the MCP server so it exposes
that directory to the model.
