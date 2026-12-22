#!/usr/bin/env bash
# Phase 2 Mac mini (192.168.3.6) one-shot idempotent environment setup.
# Strictly native macOS Python 3.12 + ffmpeg + BaiduPCS-Go (NO Docker, NO AI/LLM).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
VENV_DIR="${REPO_ROOT}/.venv"
INSTALL_DEMUCS="${INSTALL_DEMUCS:-0}"
START_EP="${START_EP:-1}"
END_EP="${END_EP:-800}"
MIN_FREE_GB="${MIN_FREE_GB:-10.0}"

echo "=== Conan Phase 2 Mac mini Setup ==="
echo "Repo root : ${REPO_ROOT}"

# 1. Create Python 3.12 virtual environment (never use system Python 3.15!)
if command -v uv >/dev/null 2>&1; then
    echo "[1/4] Creating Python 3.12 .venv via uv..."
    uv venv --python 3.12 "${VENV_DIR}" --allow-existing
    PIP_CMD=(uv pip install --python "${VENV_DIR}/bin/python")
elif command -v python3.12 >/dev/null 2>&1; then
    echo "[1/4] Creating Python 3.12 .venv via python3.12 -m venv..."
    python3.12 -m venv "${VENV_DIR}"
    PIP_CMD=("${VENV_DIR}/bin/pip" install)
else
    echo "ERROR: Neither 'uv' nor 'python3.12' found in PATH!" >&2
    exit 1
fi

# 2. Install sushi-bee and conan-pipeline (zero PyTorch by default — lightweight for 55 GiB disk!)
echo "[2/4] Installing tools/sushi-bee and tools/conan_pipeline..."
"${PIP_CMD[@]}" -e "${REPO_ROOT}/tools/sushi-bee"
if [[ "${INSTALL_DEMUCS}" == "1" ]]; then
    echo "  (optional) Installing Demucs extra for --refinement alg2_then_alg1..."
    "${PIP_CMD[@]}" -e "${REPO_ROOT}/tools/conan_pipeline[demucs]"
else
    "${PIP_CMD[@]}" -e "${REPO_ROOT}/tools/conan_pipeline"
fi

# 3. Verify preflight (Python 3.12, ffmpeg, free disk >= 10 GiB, BaiduPCS-Go who/quota, B34<->A35 anchor)
echo "[3/4] Running Phase 2 preflight check..."
"${VENV_DIR}/bin/conan-phase2" --repo-root "${REPO_ROOT}" preflight --min-free-gb "${MIN_FREE_GB}"

# 4. Initialize SQLite WAL ledger (idempotent — safe to re-run!)
echo "[4/4] Initializing SQLite WAL ledger (EP${START_EP}..${END_EP})..."
"${VENV_DIR}/bin/conan-phase2" --repo-root "${REPO_ROOT}" init --start "${START_EP}" --end "${END_EP}"
"${VENV_DIR}/bin/conan-phase2" --repo-root "${REPO_ROOT}" status

echo ""
echo "Setup complete! Start unattended rolling batches with:"
echo "  ${SCRIPT_DIR}/run_daemon.sh"
