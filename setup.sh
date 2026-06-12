#!/usr/bin/env bash
# Tryn — one-command setup (macOS / Linux).
# Creates a Python venv, installs the backend, and installs the web UI deps.
# Usage:  ./setup.sh
set -e

echo "==> Tryn setup starting..."

# 1. Python virtual environment
if [ ! -d ".venv" ]; then
  echo "==> Creating Python virtual environment (.venv)"
  python3 -m venv .venv
fi
PY=".venv/bin/python"

# 2. Backend
echo "==> Installing backend (this may take a few minutes)"
"$PY" -m pip install --upgrade pip --quiet
"$PY" -m pip install -e ".[server,llm]" --quiet

# 3. Web UI
if command -v npm >/dev/null 2>&1; then
  echo "==> Installing web UI dependencies"
  (cd web && npm install --silent)
else
  echo "!! npm not found — skipping web UI. Install Node.js to use the dashboard."
fi

# 4. .env from example
if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "==> Created .env (edit it to set your LLM provider / webhook)"
fi

echo ""
echo "==> Setup complete!  Next: ./start.sh"
