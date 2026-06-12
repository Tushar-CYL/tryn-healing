#!/usr/bin/env bash
# Tryn — start the backend API and (if available) the web UI.
# Usage:  ./start.sh
set -e
PY=".venv/bin/python"

if [ ! -f "$PY" ]; then
  echo "!! .venv not found. Run ./setup.sh first."
  exit 1
fi

# Load .env into the environment.
if [ -f ".env" ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

echo "==> Starting Tryn API on http://localhost:8000"
"$PY" -m uvicorn healer.api:create_app --factory --port 8000 &
API_PID=$!

# Stop the API when this script exits.
trap 'kill $API_PID 2>/dev/null || true' EXIT

if command -v npm >/dev/null 2>&1; then
  echo "==> Starting web dashboard on http://localhost:5173"
  (cd web && npm run dev)
else
  echo "==> API running. Open http://localhost:8000/health to verify."
  wait $API_PID
fi
