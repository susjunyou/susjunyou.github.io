# Logo sources

Each file here is the organisation's own mark, downloaded from that
organisation's own site on 2026-08-05. They are inputs only: `python3 build.py
--assets` normalises them into `assets/img/logo-<slug>.png` (64×64, transparent),
and the pages reference the generated files.

| file | source |
| --- | --- |
| `pku.png` | `https://www.pku.edu.cn/pku_logo_red.png` — the university seal |
| `sustech.png` | `https://www.sustech.edu.cn/uploads/logo1.png` — the university emblem |
| `bytedance.png` | site icon of `https://www.bytedance.com/zh/` (inline data URI, 300×300) |
| `locationmind.png` | `https://locationmind.com/wp-content/themes/lm202006/assets/icon/apple-touch-icon.png` |

`sustech.png` and `locationmind.png` arrive on an opaque white background; the
builder keys that white out so the marks sit on the page background in both the
light and the dark theme. `pku.png` and `bytedance.png` are already transparent
and are left alone.

These are third-party trademarks, used here only to identify the schools and
employers named beside them.
