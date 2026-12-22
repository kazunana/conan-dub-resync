#!/usr/bin/env bash
# Unattended Mac mini Phase 2 rolling-batch runner & launchd guardian entry point.
# - Uses macOS `caffeinate -is` to prevent idle sleep while processing.
# - Exits silently with rc=0 if another Phase 2 worker already holds engine.lock
#   (prevents empty log spam when polled by launchd StartInterval=300).
# - Clears HTTP/HTTPS proxy vars so BaiduPCS-Go connects directly without proxy drops.
# - Rotates logs (keeps last 20) to protect the 55 GiB Mac mini SSD.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
VENV_BIN="${REPO_ROOT}/.venv/bin"
WORK_DIR="${REPO_ROOT}/work/phase2"
LOG_DIR="${WORK_DIR}/logs"
LOCK_FILE="${WORK_DIR}/engine.lock"
mkdir -p "${LOG_DIR}"

# Ensure Homebrew & user bins are in PATH even under bare launchd environment
export PATH="/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin:/usr/bin:/bin:${PATH:-}"
# Never route BaiduPCS-Go or local Gitea through desktop proxy vars
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy || true

# Configurable via environment variables (hardened Mac mini EP1..800 defaults)
BATCH_SIZE="${BATCH_SIZE:-6}"           # 6 eps/batch (<= 3 GB peak with 4 CPU workers)
MAX_PARTS="${MAX_PARTS:-10}"            # cap total A-parts per batch
MAX_BATCHES="${MAX_BATCHES:-0}"         # 0 = run continuously until range done
REFINEMENT="${REFINEMENT:-alg2}"        # alg2 (2.5s zero-ML) | alg2_then_alg1 | none
MIN_FREE_GB="${MIN_FREE_GB:-10.0}"      # halt safely if free disk drops below 10 GiB
START_EP="${START_EP:-1}"
END_EP="${END_EP:-800}"
TURBO_START="${TURBO_START:-4}"         # 04:00 (after sleep)
TURBO_END="${TURBO_END:-18}"            # 18:00 (before off work)
TURBO_CPU="${TURBO_CPU:-4}"
GENTLE_CPU="${GENTLE_CPU:-3}"
TURBO_DL="${TURBO_DL:-2}"
GENTLE_DL="${GENTLE_DL:-1}"
TURBO_UP="${TURBO_UP:-3}"
GENTLE_UP="${GENTLE_UP:-2}"
TURBO_PCS_P="${TURBO_PCS_P:-8}"
GENTLE_PCS_P="${GENTLE_PCS_P:-2}"
EXTRA_ARGS="${EXTRA_ARGS:-}"            # e.g. "--strict-git"

# Fast polite lock check BEFORE creating a timestamped log file (avoids log spam under StartInterval!)
if ! "${VENV_BIN}/python" -c '
import fcntl, os, sys
p = sys.argv[1]
os.makedirs(os.path.dirname(p), exist_ok=True)
fd = os.open(p, os.O_CREAT | os.O_RDWR, 0o644)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    fcntl.flock(fd, fcntl.LOCK_UN)
    os.close(fd)
    sys.exit(0)
except BlockingIOError:
    os.close(fd)
    sys.exit(11)
' "${LOCK_FILE}"; then
    # Another worker is actively running — polite zero-work exit for launchd guardian
    exit 0
fi

# Skip spawning a new log file if all episodes in [START_EP, END_EP] are already finished
if [[ -f "${WORK_DIR}/ledger.db" ]]; then
    REMAINING="$("${VENV_BIN}/python" -c '
import sqlite3, sys
db, lo, hi = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
conn = sqlite3.connect(db)
n = conn.execute(
    "SELECT COUNT(*) FROM episodes WHERE b_ep BETWEEN ? AND ? "
    "AND state NOT IN (\"cleaned\", \"needs_mbp\", \"skipped_no_source\")",
    (lo, hi),
).fetchone()[0]
conn.close()
print(n)
' "${WORK_DIR}/ledger.db" "${START_EP}" "${END_EP}" 2>/dev/null || echo "1")"
    if [[ "${REMAINING}" == "0" ]]; then
        exit 0
    fi
fi

TS="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${LOG_DIR}/phase2_${TS}.log"
touch "${LOG_FILE}"
ln -sf "${LOG_FILE}" "${LOG_DIR}/latest.log"

# Keep only last 20 log files to protect 55 GiB SSD (pipefail-safe)
"${VENV_BIN}/python" -c '
import glob, os, sys
logs = sorted(glob.glob(os.path.join(sys.argv[1], "phase2_*.log")), key=os.path.getmtime, reverse=True)
for old in logs[20:]:
    try:
        os.remove(old)
    except OSError:
        pass
' "${LOG_DIR}" || true

echo "[$(date '+%F %T')] Starting Conan Phase 2 Engine (EP${START_EP}..${END_EP}, batch=${BATCH_SIZE}, min_free=${MIN_FREE_GB}GiB, ref=${REFINEMENT})" >> "${LOG_FILE}"

# shellcheck disable=SC2086
CMD=(
    caffeinate -is "${VENV_BIN}/conan-phase2"
    --repo-root "${REPO_ROOT}"
    run
    --batch-size "${BATCH_SIZE}"
    --max-parts "${MAX_PARTS}"
    --max-batches "${MAX_BATCHES}"
    --start "${START_EP}"
    --end "${END_EP}"
    --refinement "${REFINEMENT}"
    --min-free-gb "${MIN_FREE_GB}"
    --turbo-start "${TURBO_START}"
    --turbo-end "${TURBO_END}"
    --turbo-cpu-workers "${TURBO_CPU}"
    --gentle-cpu-workers "${GENTLE_CPU}"
    --turbo-dl-workers "${TURBO_DL}"
    --gentle-dl-workers "${GENTLE_DL}"
    --turbo-up-workers "${TURBO_UP}"
    --gentle-up-workers "${GENTLE_UP}"
    --turbo-pcs-parallel "${TURBO_PCS_P}"
    --gentle-pcs-parallel "${GENTLE_PCS_P}"
    --upload-extracted-m4a
    --git-push
)
if [[ -n "${EXTRA_ARGS}" ]]; then
    # shellcheck disable=SC2206
    CMD+=(${EXTRA_ARGS})
fi

if [[ -t 1 ]]; then
    echo "Log file: ${LOG_FILE}"
    exec "${CMD[@]}" 2>&1 | tee -a "${LOG_FILE}"
else
    # Under launchd: direct exec preserves exact PID for graceful SIGTERM delivery
    exec "${CMD[@]}" >> "${LOG_FILE}" 2>&1
fi
