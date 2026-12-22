#!/usr/bin/env bash
set -euo pipefail
ROOT="/Users/dingyi/柯南"
PORT="${1:-18765}"
echo "Starting Conan AV Sync Studio on http://127.0.0.1:${PORT} ..."
exec "${ROOT}/.venv/bin/python" "${ROOT}/tools/sync_inspector/server.py" --host 127.0.0.1 --port "${PORT}"
