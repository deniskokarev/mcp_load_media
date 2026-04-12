# mcp_browser

MCP server that browses the local filesystem and renders images inline in the llama.cpp WebUI.

## Docs

- [Research](docs/research.md) — protocol internals, rendering pipeline, caveats
- [Implementation strategy](docs/implementation.md) — architecture, build order, overall plan
- [Environment](docs/environment.md) — how to start llama.cpp, model paths, working dir

## E2E test skill

Once `scripts/test_hello.py` is green, "implement X and run e2e tests" is a
complete instruction. The test script handles start/stop of llama.cpp and the
MCP server — see [Implementation strategy](docs/implementation.md) Phase 0 for details.
