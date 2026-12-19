#!/usr/bin/env bash
set -euo pipefail

# ComplianceFlow SaaS — Unified Launcher (Frontend SPA + Backend FastAPI)
# Usage:
#   ./start.sh              # Start dev server with auto-reload on http://127.0.0.1:8000
#   HOST=0.0.0.0 PORT=9000 ./start.sh
#   ./start.sh --no-reload  # Start without auto-reload

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"
RELOAD_FLAG="--reload"

for arg in "$@"; do
  case "$arg" in
    --no-reload) RELOAD_FLAG="" ;;
    --help|-h)
      echo "Usage: ./start.sh [--no-reload]"
      echo "Environment variables: HOST (default 127.0.0.1), PORT (default 8000)"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

# Locate Python interpreter (supports Linux/macOS/WSL and Windows Git Bash)
if [[ -x "$SCRIPT_DIR/.venv/bin/python" ]]; then
  PYTHON="$SCRIPT_DIR/.venv/bin/python"
elif [[ -x "$SCRIPT_DIR/.venv/Scripts/python.exe" ]]; then
  PYTHON="$SCRIPT_DIR/.venv/Scripts/python.exe"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON="python"
else
  echo "Error: Python not found. Create a virtualenv at .venv or install Python 3." >&2
  exit 1
fi

if ! "$PYTHON" -m uvicorn --version >/dev/null 2>&1; then
  echo "Error: uvicorn is not installed for '$PYTHON'." >&2
  echo "Install dependencies with: \"$PYTHON\" -m pip install -r requirements.txt" >&2
  exit 1
fi

# Verify frontend build files exist
if [[ ! -f "$SCRIPT_DIR/static/index.html" ]]; then
  echo "Warning: static/index.html not found — only the API backend will be served." >&2
fi

DISPLAY_HOST="$HOST"
if [[ "$DISPLAY_HOST" == "0.0.0.0" ]]; then
  DISPLAY_HOST="127.0.0.1"
fi

echo "============================================================"
echo "  ComplianceFlow SaaS (Frontend + Backend)"
echo "------------------------------------------------------------"
echo "  Python:       $PYTHON"
echo "  Main Portal:  http://${DISPLAY_HOST}:${PORT}/"
echo "  Storefront:   http://${DISPLAY_HOST}:${PORT}/store"
echo "  API Docs:     http://${DISPLAY_HOST}:${PORT}/docs"
echo "  Health:       http://${DISPLAY_HOST}:${PORT}/health"
echo "  Mode:         ${RELOAD_FLAG:-production (no reload)}"
echo "============================================================"
echo "Press Ctrl+C to stop the server."
echo ""

if [[ -n "$RELOAD_FLAG" ]]; then
  exec "$PYTHON" -m uvicorn app.main:app --host "$HOST" --port "$PORT" --reload
else
  exec "$PYTHON" -m uvicorn app.main:app --host "$HOST" --port "$PORT"
fi
