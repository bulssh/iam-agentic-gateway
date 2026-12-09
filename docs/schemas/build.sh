#!/usr/bin/env bash
# Régénère les schémas du CR final : SVG (dans svg/) puis PNG x3 (dans le dossier donné, par défaut png/).
# Prérequis : python3, node et Playwright avec Chromium (require('playwright')).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out_png="${1:-$here/png}"
python3 "$here/src/render.py" "$here/svg"
mkdir -p "$out_png"
cp "$here"/svg/*.svg "$out_png"/
node "$here/src/topng.js" "$out_png"/*.svg
[ "$out_png" = "$here/svg" ] || rm -f "$out_png"/*.svg
