---
name: llamacpp
description: Manage llama-server (start, stop, status). Use when asked to start/restart/stop llamacpp or check if it's running.
argument-hint: [start|stop|status]
---

```bash
.venv/bin/python -m test_script.llamacpp {start,stop,status}
```

Pass `--remote` to `start` only when remote access is explicitly requested.

If a specific model is requested, update `models.default` in `env.yaml` first.
