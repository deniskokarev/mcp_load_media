# mcp_browser

MCP server that browses the local filesystem and renders images inline in the llama.cpp WebUI.

## Docs

- [Research](docs/research.md) — protocol internals, rendering pipeline, caveats
- [Implementation strategy](docs/implementation.md) — architecture, build order, overall plan
- [Environment](docs/environment.md) — how to start llama.cpp, model paths, model compatibility
- [Testing strategy](docs/testing.md) — architecture diagram, quick start, what is not covered
- [Progress log](docs/progress.md) — session-by-session progress, **read this first when resuming**

## Skills

Project skills live in `.claude/skills/` and are invocable as slash commands:

- `/start-llamacpp [model]` — start or restart llama-server (fuzzy model match, mmproj detection)
- `/start-mcp [hello|browser]` — start or restart the MCP server
- `/test-mcp` — run the e2e test, restarting services if needed

## Progress log

Session progress is tracked in [docs/progress.md](docs/progress.md). Each session
appends a dated entry with what was built, key findings, and a "pick up here"
checklist for the next session. **Always read `docs/progress.md` first when
resuming work.**

## Project settings

`.claude/settings.json` — project-scoped Claude Code permissions (allows all
tools without per-call prompts, scoped to this directory only).
