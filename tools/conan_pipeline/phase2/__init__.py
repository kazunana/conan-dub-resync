"""Phase 2 — Zero-AI Deterministic Mac mini SQLite State-Machine Batch Engine.

Designed strictly for the idle Mac mini (192.168.3.6, macOS arm64, Python 3.12,
~55 GiB free internal disk, zero Antigravity / zero LLM API calls):
  - Rolling small batches (5-10 eps, <= 5 GB local peak; concurrency=1 for MKV extraction)
  - Crash-safe SQLite WAL state machine:
      pending -> downloaded -> shifted -> applied -> verified -> uploaded -> cleaned
      (+ skipped_no_source, retry_or_review, needs_mbp)
  - 4-step anti-data-loss gate before ANY temporary file cleanup:
      upload (--norapid) -> ls -l size/MD5 verify -> git commit ledger -> clean
"""

from conan_pipeline.phase2.ledger import (
    MISSING_B_M4A_RANGES,
    MISSING_NETFLIX_SOURCE_EPS,
    VALID_STATES,
    EpisodeRecord,
    Phase2Ledger,
)

__all__ = [
    "EpisodeRecord",
    "MISSING_B_M4A_RANGES",
    "MISSING_NETFLIX_SOURCE_EPS",
    "Phase2Ledger",
    "VALID_STATES",
]
