# test_content

Test fixtures for `mcp_browser` e2e tests.

## Committed files

| File | Content |
|------|---------|
| `identity.txt` | "My name is Peter The Great." — text tool test |
| `generate.py` | Script that renders all binary fixtures |

## Generated files (gitignored)

Run `generate.py` once to create them, or let `test_script/test_mcp.py` do it
automatically on first run.

| File | Size | Purpose |
|------|------|---------|
| `peter_second.jpg` | 600×400 JPEG | Vision test — text "Peter The Second" |
| `peter_third.jpg` | 2000×1400 JPEG | Vision test — large image, resized to 1280px on read |
| `peter_fourth.pdf` | single page | PDF text-extraction test — "Peter The Fourth" |
| `garbage.mp4` | 4 KB random bytes | Excluded (video/mp4) — appears in `show_problems` |
| `garbage.zip` | 2 KB random bytes | Excluded (application/zip) — appears in `show_problems` |

## Regenerating

```bash
.venv/bin/python test_content/generate.py           # only if missing
.venv/bin/python test_content/generate.py --force   # always regenerate
```

Requires `Pillow` and `fpdf2` (both in `requirements.txt`).
