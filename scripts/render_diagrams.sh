#!/usr/bin/env bash
# Render mermaid sources in docs/diagrams/*.mmd to PNGs in docs/images/.
# Uses the mermaid.ink HTTP renderer (no Chromium download required).
# Run any time the .mmd sources change.

set -euo pipefail

DIAGRAMS_DIR="docs/diagrams"
IMAGES_DIR="docs/images"
SCALE="${MERMAID_SCALE:-2}"
WIDTH="${MERMAID_WIDTH:-1600}"

mkdir -p "$IMAGES_DIR"

if [[ ! -d "$DIAGRAMS_DIR" ]]; then
    echo "no $DIAGRAMS_DIR/ — nothing to render"
    exit 0
fi

shopt -s nullglob
for src in "$DIAGRAMS_DIR"/*.mmd; do
    base="$(basename "$src" .mmd)"
    out="$IMAGES_DIR/${base}.png"
    echo "[render] $src -> $out"
    token="$(python3 - <<PY "$src"
import base64, json, sys, zlib

src_path = sys.argv[1]
with open(src_path) as f:
    code = f.read()

payload = json.dumps({
    "code": code,
    "mermaid": {"theme": "default"},
}).encode()
compressed = zlib.compress(payload, 9)
print(base64.urlsafe_b64encode(compressed).decode().rstrip("="))
PY
)"
    # mermaid.ink requires width/height when scale is specified.
    url="https://mermaid.ink/img/pako:${token}?type=png&width=${WIDTH}&scale=${SCALE}"
    # -fS makes curl fail loudly on HTTP errors instead of writing the error body.
    curl -fSL --retry 3 --retry-delay 2 -o "$out" "$url"
done

echo "[render] done. images in $IMAGES_DIR/"
