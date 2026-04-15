---
name: start-llamacpp
description: Start or restart llama-server with a given model name (fuzzy match). Handles mmproj detection, PID management, and log routing to run/. Use when asked to start/restart llamacpp or switch model.
argument-hint: [model name or keyword]
---

## Steps

1. **Read `env.yaml`** — get `models.dir`, `server.exe`, `server.host`, `server.port`.

2. **Resolve the model file** from `$ARGUMENTS` (e.g. "qwen3", "gemma 12b", "mistral small").
   List `*.gguf` files in `models.dir` excluding `mmproj-*` and pick the best substring match.
   If ambiguous, list candidates and ask. If no argument given, use `models.chat_tools` from env.yaml.

3. **Find a matching mmproj** — look for `mmproj-*` whose name shares the model family keyword
   (e.g. "gemma3", "Mistral-Small"). If found, set `LLAMA_MMPROJ`. If the model is known to
   lack vision (e.g. Qwen3 4B), skip it. Consult `docs/environment.md` compatibility table.

4. **Kill existing instance** using only the PID in `run/llamacpp.pid`:
   - If `run/llamacpp.pid` does not exist or the PID is not alive, proceed.
   - If alive: `kill <pid>`, wait up to 5 s for it to exit, then verify it's gone.
   - **Do NOT use `pkill`, `killall`, or any pattern-based kill.** Only ever kill
     the specific PID from the file — there may be other llama-server processes on
     the system that must not be touched.
   - If the PID is still alive after 5 s, **stop and warn the user** — do not
     escalate to force-kill or pattern-kill without explicit instruction.

5. **Start**:
   ```bash
   LLAMA_MODEL=<resolved_path> [LLAMA_MMPROJ=<path>] test_script/start_llamacpp.py [--mcp-url URL] [--remote]
   ```
   `--mcp-url` defaults to `http://127.0.0.1:9090/sse`.
   Script writes `run/llamacpp.pid` and `run/llamacpp.log` automatically.

6. **Wait for readiness** — poll `GET http://<host>:<port>/health` until `{"status":"ok"}`,
   timeout 60 s. On failure tail `run/llamacpp.log`.

7. **Report** model loaded, PID, port.

## Notes

- `--jinja` is already in `start_llamacpp.py` — required for tool calling.
- `run/llamacpp.log` is truncated on each start (script uses `>`, not `>>`).
- llama-server binds to `127.0.0.1` by default. Pass `--remote` as the second
  argument (after MCP_URL) or set `LLAMA_REMOTE=1` only when remote access is
  explicitly requested by the user.
