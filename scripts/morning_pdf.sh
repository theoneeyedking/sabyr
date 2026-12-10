#!/usr/bin/env bash
# Утренняя карточка для печати: docs/MORNING.md → docs/MORNING.pdf (одна страница A4).
# Всё в Docker: Markdown → HTML (python-markdown), HTML → PDF (Chromium из образа Playwright).
#   make morning-pdf
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PW_IMAGE="${PW_IMAGE:-mcr.microsoft.com/playwright:v1.65.1-noble}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT; chmod 777 "$TMP"

docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT":/w:ro -v "$TMP":/out python:3.12-slim sh -c '
  pip install -q --user markdown==3.7 >/dev/null 2>&1
  python - <<PY
import markdown, pathlib
body = markdown.markdown(pathlib.Path("/w/docs/MORNING.md").read_text(), extensions=["tables", "fenced_code"])
css = """
@page { size: A4; margin: 9mm 10mm; }
@font-face { font-family: Onest; src: url(file:///w/mobile/assets/fonts/Onest_400Regular.ttf); }
@font-face { font-family: Onest; font-weight: 700; src: url(file:///w/mobile/assets/fonts/Onest_700Bold.ttf); }
body { font: 8.6pt/1.32 Onest, "DejaVu Sans", sans-serif; color: #111; margin: 0; }
h1 { font-size: 15pt; margin: 0 0 3pt; } h2 { font-size: 10.5pt; margin: 7pt 0 3pt; color: #14365f; }
p { margin: 3pt 0; } ol, ul { margin: 3pt 0; padding-left: 14pt; }
table { border-collapse: collapse; width: 100%; margin: 3pt 0; }
th, td { border: 0.5pt solid #999; padding: 2pt 4pt; text-align: left; vertical-align: top; }
th { background: #eef2f7; }
code { font: 7.8pt "DejaVu Sans Mono", monospace; background: #f1f3f5; padding: 0 2pt; }
pre { background: #f1f3f5; padding: 4pt 6pt; margin: 3pt 0; } pre code { background: none; font-size: 9pt; }
a { color: inherit; text-decoration: none; }
"""
pathlib.Path("/out/morning.html").write_text(f"<!doctype html><meta charset=utf-8><style>{css}</style>{body}")
PY'

docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT":/w:ro -v "$TMP":/out "$PW_IMAGE" sh -c '
  CHROME="$(ls -d /ms-playwright/chromium-*/chrome-linux*/chrome | head -1)"
  "$CHROME" --headless --no-sandbox --disable-gpu --allow-file-access-from-files --no-pdf-header-footer \
    --print-to-pdf=/out/MORNING.pdf file:///out/morning.html >/dev/null 2>&1'

cp "$TMP/MORNING.pdf" "$ROOT/docs/MORNING.pdf"
echo "✓ docs/MORNING.pdf"
