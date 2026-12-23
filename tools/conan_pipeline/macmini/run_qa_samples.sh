#!/usr/bin/env bash
# Post-800 automatic 15-episode stratified 720p QA video sampler for Mac mini.
# Polled every 5 minutes by com.dingyi.conan-qa-samples LaunchAgent:
#   - Exits silently (rc=0, no new log) while EP1..800 still has pending episodes,
#     when already running (qa_samples.lock), or after .completed.json is written.
#   - Once EP1..800 finishes, wakes once under `caffeinate -is`, encodes 10 Tier A
#     + 5 Tier B evenly-distributed 720p MP4s, keeps them locally in
#     output/qa_samples_720p/, uploads & ls-l verifies to Baidu Netdisk
#     /大工程 柯南/质量抽检720p/, and pushes the 15-ep manifest to GitHub.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
VENV_PY="${REPO_ROOT}/.venv/bin/python"
WORK_DIR="${REPO_ROOT}/work/phase2"
OUT_DIR="${REPO_ROOT}/output/qa_samples_720p"
LOG_DIR="${WORK_DIR}/logs"
LOCK_FILE="${WORK_DIR}/qa_samples.lock"
DONE_MARKER="${OUT_DIR}/.completed.json"
mkdir -p "${LOG_DIR}"

export PATH="/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin:/usr/bin:/bin:${PATH:-}"
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy || true

START_EP="${START_EP:-1}"
END_EP="${END_EP:-800}"
TIER_A="${TIER_A:-10}"
TIER_B="${TIER_B:-5}"
MIN_FREE_GB="${MIN_FREE_GB:-10.0}"

# 1. Already completed -> zero-overhead idle exit
if [[ -f "${DONE_MARKER}" ]]; then
    exit 0
fi

# 2. Still waiting for Phase 2 EP1..800 to finish -> zero-overhead exit
if [[ ! -f "${WORK_DIR}/ledger.db" ]]; then
    exit 0
fi
REMAINING="$("${VENV_PY}" -c '
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1], timeout=30.0)
n = conn.execute(
    "SELECT COUNT(*) FROM episodes WHERE b_ep BETWEEN ? AND ? "
    "AND state NOT IN (\"cleaned\", \"needs_mbp\", \"skipped_no_source\")",
    (int(sys.argv[2]), int(sys.argv[3])),
).fetchone()[0]
conn.close()
print(n)
' "${WORK_DIR}/ledger.db" "${START_EP}" "${END_EP}" 2>/dev/null || echo "1")"
if [[ "${REMAINING}" != "0" ]]; then
    exit 0
fi

# 3. Single-instance lock check BEFORE creating a log file
if ! "${VENV_PY}" -c '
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
    exit 0
fi

TS="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${LOG_DIR}/qa_samples_${TS}.log"
touch "${LOG_FILE}"
ln -sf "${LOG_FILE}" "${LOG_DIR}/qa_samples_latest.log"

echo "[$(date '+%F %T')] EP${START_EP}..${END_EP} completed! Starting 720p QA sample build (${TIER_A} Tier A + ${TIER_B} Tier B)" >> "${LOG_FILE}"

CMD=(
    caffeinate -is "${VENV_PY}" -m conan_pipeline.phase2.qa_sample_videos
    --repo-root "${REPO_ROOT}"
    --start "${START_EP}"
    --end "${END_EP}"
    --tier-a "${TIER_A}"
    --tier-b "${TIER_B}"
    --min-free-gb "${MIN_FREE_GB}"
)

if [[ -t 1 ]]; then
    exec "${CMD[@]}" 2>&1 | tee -a "${LOG_FILE}"
else
    exec "${CMD[@]}" >> "${LOG_FILE}" 2>&1
fi
