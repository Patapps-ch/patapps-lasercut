#!/usr/bin/env bash
# Lance TOUTE la suite de tests PixiForge (backend + frontend) et sort non-zéro
# au moindre échec. Utilisé pour la boucle de tests et la CI.
#
# Prérequis : python3 (>=3.12) + node/npm disponibles.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export DATA_DIR="${DATA_DIR:-$(mktemp -d)}"

echo "=== Backend : installation (editable + dev) ==="
cd "$ROOT/backend"
python3 -m pip install -e ".[dev]" >/dev/null

echo "=== Backend : ruff ==="
python3 -m ruff check app tests

echo "=== Backend : pytest ==="
PYTHONPATH="$ROOT/backend" python3 -m pytest tests -q

echo "=== Backend : smoke e2e (serveur + simulateur + WebSocket) ==="
PYTHONPATH="$ROOT/backend" python3 "$ROOT/tools/e2e_smoke.py"

echo "=== Frontend : install + build + tests ==="
cd "$ROOT/frontend"
npm ci
npm run build
npm test

echo ""
echo "=== TOUS LES TESTS OK ==="
