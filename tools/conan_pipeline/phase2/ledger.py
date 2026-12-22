"""SQLite WAL state-machine ledger for Phase 2 Mac mini batch processing.

State machine (AGENTS.md §5 & docs/02 §7):
  pending -> downloaded -> shifted -> applied -> verified -> uploaded -> cleaned
  applied / shifted -> retry_or_review -> shifted (retry ladder) | needs_mbp
  pending -> skipped_no_source (1029, 1038, 1042, 1061)

Every state transition is atomic and recorded in ``state_events`` for auditability
and zero-loss crash recovery across reboots or SIGTERM interruptions.
"""

from __future__ import annotations

import contextlib
import csv
import fcntl
import json
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

# Known NetflixJP missing source episodes (docs/01 §3)
MISSING_NETFLIX_SOURCE_EPS = frozenset({1029, 1038, 1042, 1061})

# Known B日 ranges lacking usable pre-extracted .m4a (must extract from MKV 1-by-1 & delete MKV!)
# Includes 48-123 (truncated <10MB .m4a in 1-123 网飞日配), 219-262, and 965-1067.
MISSING_B_M4A_RANGES: Tuple[Tuple[int, int], ...] = (
    (48, 123),
    (219, 262),
    (965, 1067),
)

VALID_STATES = (
    "pending",
    "downloaded",
    "shifted",
    "applied",
    "verified",
    "retry_or_review",
    "needs_mbp",
    "uploaded",
    "cleaned",
    "skipped_no_source",
)

IN_FLIGHT_STATES = ("downloaded", "shifted", "applied", "verified", "uploaded")
TERMINAL_STATES = ("cleaned", "skipped_no_source", "needs_mbp")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_needs_mkv_extract(b_ep: int) -> bool:
    return any(lo <= b_ep <= hi for lo, hi in MISSING_B_M4A_RANGES)


@dataclass
class EpisodeRecord:
    b_ep: int
    a_eps: List[int]
    title_cn: str
    title_jp: str
    state: str
    batch_id: Optional[str] = None
    tier: Optional[str] = None
    retry_count: int = 0
    needs_mkv_extract: bool = False
    b_jp_source_mode: Optional[str] = None
    refinement_method: Optional[str] = None
    refinement_speed_ratio: float = 1.0
    valid_rate: Optional[float] = None
    dur_a: Optional[float] = None
    dur_b: Optional[float] = None
    dur_out: Optional[float] = None
    dur_err: Optional[float] = None
    rt_median_abs_lag_ms: Optional[float] = None
    tw_median_lag_ms: Optional[float] = None
    tw_drift_ms: Optional[float] = None
    l1_tw_median_lag_ms: Optional[float] = None
    shift_path: Optional[str] = None
    tw_shift_path: Optional[str] = None
    audio_path: Optional[str] = None
    sub_ass_path: Optional[str] = None
    sub_srt_path: Optional[str] = None
    dm_tw_path: Optional[str] = None
    dm_jp_path: Optional[str] = None
    plot_path: Optional[str] = None
    local_assets_json: Optional[str] = None
    uploaded_files_json: Optional[str] = None
    error_reason: Optional[str] = None
    notes: Optional[str] = None
    started_at: Optional[str] = None
    uploaded_at: Optional[str] = None
    cleaned_at: Optional[str] = None
    updated_at: Optional[str] = None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "EpisodeRecord":
        return cls(
            b_ep=int(row["b_ep"]),
            a_eps=json.loads(row["a_eps_json"]),
            title_cn=row["title_cn"] or "",
            title_jp=row["title_jp"] or "",
            state=row["state"],
            batch_id=row["batch_id"],
            tier=row["tier"],
            retry_count=int(row["retry_count"] or 0),
            needs_mkv_extract=bool(row["needs_mkv_extract"]),
            b_jp_source_mode=row["b_jp_source_mode"],
            refinement_method=row["refinement_method"],
            refinement_speed_ratio=float(row["refinement_speed_ratio"] or 1.0),
            valid_rate=row["valid_rate"],
            dur_a=row["dur_a"],
            dur_b=row["dur_b"],
            dur_out=row["dur_out"],
            dur_err=row["dur_err"],
            rt_median_abs_lag_ms=row["rt_median_abs_lag_ms"],
            tw_median_lag_ms=row["tw_median_lag_ms"],
            tw_drift_ms=row["tw_drift_ms"],
            l1_tw_median_lag_ms=row["l1_tw_median_lag_ms"],
            shift_path=row["shift_path"],
            tw_shift_path=row["tw_shift_path"],
            audio_path=row["audio_path"],
            sub_ass_path=row["sub_ass_path"],
            sub_srt_path=row["sub_srt_path"],
            dm_tw_path=row["dm_tw_path"],
            dm_jp_path=row["dm_jp_path"],
            plot_path=row["plot_path"],
            local_assets_json=row["local_assets_json"],
            uploaded_files_json=row["uploaded_files_json"],
            error_reason=row["error_reason"],
            notes=row["notes"],
            started_at=row["started_at"],
            uploaded_at=row["uploaded_at"],
            cleaned_at=row["cleaned_at"],
            updated_at=row["updated_at"],
        )


SCHEMA_SQL = f"""
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 30000;

CREATE TABLE IF NOT EXISTS episodes (
    b_ep                    INTEGER PRIMARY KEY,
    a_eps_json              TEXT NOT NULL,
    title_cn                TEXT DEFAULT '',
    title_jp                TEXT DEFAULT '',
    state                   TEXT NOT NULL CHECK (state IN ({",".join(repr(s) for s in VALID_STATES)})),
    batch_id                TEXT,
    tier                    TEXT CHECK (tier IS NULL OR tier IN ('A', 'B', 'C')),
    retry_count             INTEGER NOT NULL DEFAULT 0,
    needs_mkv_extract       INTEGER NOT NULL DEFAULT 0,
    b_jp_source_mode        TEXT,
    refinement_method       TEXT,
    refinement_speed_ratio  REAL NOT NULL DEFAULT 1.0,
    valid_rate              REAL,
    dur_a                   REAL,
    dur_b                   REAL,
    dur_out                 REAL,
    dur_err                 REAL,
    rt_median_abs_lag_ms    REAL,
    tw_median_lag_ms        REAL,
    tw_drift_ms             REAL,
    l1_tw_median_lag_ms     REAL,
    shift_path              TEXT,
    tw_shift_path           TEXT,
    audio_path              TEXT,
    sub_ass_path            TEXT,
    sub_srt_path            TEXT,
    dm_tw_path              TEXT,
    dm_jp_path              TEXT,
    plot_path               TEXT,
    local_assets_json       TEXT,
    uploaded_files_json     TEXT,
    error_reason            TEXT,
    notes                   TEXT,
    started_at              TEXT,
    uploaded_at             TEXT,
    cleaned_at              TEXT,
    updated_at              TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_episodes_state ON episodes(state);
CREATE INDEX IF NOT EXISTS idx_episodes_batch ON episodes(batch_id);
CREATE INDEX IF NOT EXISTS idx_episodes_tier ON episodes(tier);

CREATE TABLE IF NOT EXISTS batches (
    batch_id        TEXT PRIMARY KEY,
    ep_list_json    TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'running',
    peak_work_mb    REAL DEFAULT 0.0,
    git_committed   INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    finished_at     TEXT
);

CREATE TABLE IF NOT EXISTS state_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    b_ep        INTEGER NOT NULL,
    from_state  TEXT,
    to_state    TEXT NOT NULL,
    detail      TEXT DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_ep ON state_events(b_ep);
"""

_UPDATABLE_COLUMNS = frozenset({
    "batch_id",
    "tier",
    "retry_count",
    "needs_mkv_extract",
    "b_jp_source_mode",
    "refinement_method",
    "refinement_speed_ratio",
    "valid_rate",
    "dur_a",
    "dur_b",
    "dur_out",
    "dur_err",
    "rt_median_abs_lag_ms",
    "tw_median_lag_ms",
    "tw_drift_ms",
    "l1_tw_median_lag_ms",
    "shift_path",
    "tw_shift_path",
    "audio_path",
    "sub_ass_path",
    "sub_srt_path",
    "dm_tw_path",
    "dm_jp_path",
    "plot_path",
    "local_assets_json",
    "uploaded_files_json",
    "error_reason",
    "notes",
    "started_at",
    "uploaded_at",
    "cleaned_at",
})


class AlreadyRunningError(RuntimeError):
    """Raised when another Phase 2 engine instance already holds the exclusive lock."""


@contextlib.contextmanager
def single_instance_lock(lock_path: str) -> Iterator[None]:
    """Acquire a non-blocking exclusive advisory lock (prevents double cron/launchd runs)."""
    os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
    fh = open(lock_path, "a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise AlreadyRunningError(
                f"Another Phase 2 engine instance already holds lock: {lock_path}"
            ) from exc
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()}\n")
        fh.flush()
        yield
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


class Phase2Ledger:
    """Thread-safe, crash-safe SQLite WAL state-machine ledger."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA_SQL)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "Phase2Ledger":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Initialization & Seeding
    # ------------------------------------------------------------------

    def init_from_mapping(
        self,
        mapping_path: str,
        titles_path: Optional[str] = None,
        *,
        start_ep: int = 1,
        end_ep: int = 1067,
        missing_source_eps: Sequence[int] = tuple(MISSING_NETFLIX_SOURCE_EPS),
    ) -> Dict[str, int]:
        """Idempotently seed all episodes in ``[start_ep, end_ep]`` from ``b_to_a_mapping.json``.

        Existing rows preserve their live state so ``init`` can be re-run safely.
        """
        with open(mapping_path, encoding="utf-8") as fh:
            mapping: Dict[str, List[int]] = json.load(fh)
        titles: Dict[str, Dict[str, str]] = {}
        if titles_path and os.path.exists(titles_path):
            with open(titles_path, encoding="utf-8") as fh:
                titles = json.load(fh)

        missing_set = set(int(x) for x in missing_source_eps)
        now = _utc_now()
        inserted = 0
        skipped_existing = 0
        marked_no_source = 0

        with self._conn:
            for k_str, a_eps in sorted(mapping.items(), key=lambda kv: int(kv[0])):
                b_ep = int(k_str)
                if b_ep < start_ep or b_ep > end_ep:
                    continue
                row = self._conn.execute(
                    "SELECT state FROM episodes WHERE b_ep = ?", (b_ep,)
                ).fetchone()
                if row is not None:
                    skipped_existing += 1
                    continue

                t_info = titles.get(k_str, {})
                title_cn = t_info.get("cn", "")
                title_jp = t_info.get("jp", "")
                is_missing = b_ep in missing_set
                state = "skipped_no_source" if is_missing else "pending"
                needs_mkv = 1 if (not is_missing and _default_needs_mkv_extract(b_ep)) else 0
                err = "NetflixJP source MKV missing (docs/01 §3)" if is_missing else None

                self._conn.execute(
                    """
                    INSERT INTO episodes (
                        b_ep, a_eps_json, title_cn, title_jp, state,
                        needs_mkv_extract, error_reason, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (b_ep, json.dumps(a_eps), title_cn, title_jp, state, needs_mkv, err, now),
                )
                self._conn.execute(
                    "INSERT INTO state_events (b_ep, from_state, to_state, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                    (b_ep, None, state, "seeded from b_to_a_mapping.json", now),
                )
                inserted += 1
                if is_missing:
                    marked_no_source += 1

            # Also record any explicitly known missing-source episodes in [start_ep, end_ep]
            # even if absent from mapping JSON (e.g. 1038, 1042, 1061 beyond 1032)
            for miss_ep in sorted(missing_set):
                if miss_ep < start_ep or miss_ep > end_ep:
                    continue
                row = self._conn.execute(
                    "SELECT state FROM episodes WHERE b_ep = ?", (miss_ep,)
                ).fetchone()
                if row is not None:
                    continue
                self._conn.execute(
                    """
                    INSERT INTO episodes (
                        b_ep, a_eps_json, title_cn, title_jp, state,
                        needs_mkv_extract, error_reason, updated_at
                    ) VALUES (?, '[]', '', '', 'skipped_no_source', 0, ?, ?)
                    """,
                    (miss_ep, "NetflixJP source MKV missing (docs/01 §3)", now),
                )
                self._conn.execute(
                    "INSERT INTO state_events (b_ep, from_state, to_state, detail, created_at) VALUES (?, NULL, 'skipped_no_source', ?, ?)",
                    (miss_ep, "known missing NetflixJP source", now),
                )
                inserted += 1
                marked_no_source += 1

        return {
            "inserted": inserted,
            "skipped_existing": skipped_existing,
            "marked_no_source": marked_no_source,
        }

    # ------------------------------------------------------------------
    # Queries & State Transitions
    # ------------------------------------------------------------------

    def get_episode(self, b_ep: int) -> Optional[EpisodeRecord]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM episodes WHERE b_ep = ?", (b_ep,)).fetchone()
            return EpisodeRecord.from_row(row) if row else None

    def list_episodes(
        self,
        *,
        states: Optional[Sequence[str]] = None,
        start_ep: Optional[int] = None,
        end_ep: Optional[int] = None,
    ) -> List[EpisodeRecord]:
        clauses: List[str] = []
        params: List[Any] = []
        if states:
            qs = ",".join("?" for _ in states)
            clauses.append(f"state IN ({qs})")
            params.extend(states)
        if start_ep is not None:
            clauses.append("b_ep >= ?")
            params.append(start_ep)
        if end_ep is not None:
            clauses.append("b_ep <= ?")
            params.append(end_ep)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM episodes {where} ORDER BY b_ep ASC", params
            ).fetchall()
            return [EpisodeRecord.from_row(r) for r in rows]

    def transition(
        self,
        b_ep: int,
        new_state: str,
        *,
        detail: str = "",
        **fields: Any,
    ) -> EpisodeRecord:
        """Atomically move *b_ep* to *new_state* and update optional columns."""
        if new_state not in VALID_STATES:
            raise ValueError(f"Invalid state: {new_state}")
        bad_cols = set(fields.keys()) - _UPDATABLE_COLUMNS
        if bad_cols:
            raise ValueError(f"Non-updatable columns: {sorted(bad_cols)}")

        now = _utc_now()
        with self._lock:
            with self._conn:
                cur = self._conn.execute("SELECT state FROM episodes WHERE b_ep = ?", (b_ep,)).fetchone()
                if cur is None:
                    raise KeyError(f"Episode EP{b_ep:04d} not found in ledger")
                old_state = cur["state"]

                set_parts = ["state = ?", "updated_at = ?"]
                vals: List[Any] = [new_state, now]
                for col, val in fields.items():
                    if col == "needs_mkv_extract":
                        val = 1 if val else 0
                    set_parts.append(f"{col} = ?")
                    vals.append(val)
                vals.append(b_ep)

                self._conn.execute(
                    f"UPDATE episodes SET {', '.join(set_parts)} WHERE b_ep = ?",
                    vals,
                )
                self._conn.execute(
                    "INSERT INTO state_events (b_ep, from_state, to_state, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                    (b_ep, old_state, new_state, detail[:500], now),
                )
            rec = self.get_episode(b_ep)
            assert rec is not None
            return rec

    def update_fields(self, b_ep: int, **fields: Any) -> None:
        """Update non-state metadata columns without emitting a state transition."""
        if not fields:
            return
        bad_cols = set(fields.keys()) - _UPDATABLE_COLUMNS
        if bad_cols:
            raise ValueError(f"Non-updatable columns: {sorted(bad_cols)}")
        now = _utc_now()
        set_parts = ["updated_at = ?"]
        vals: List[Any] = [now]
        for col, val in fields.items():
            if col == "needs_mkv_extract":
                val = 1 if val else 0
            set_parts.append(f"{col} = ?")
            vals.append(val)
        vals.append(b_ep)
        with self._lock:
            with self._conn:
                self._conn.execute(
                    f"UPDATE episodes SET {', '.join(set_parts)} WHERE b_ep = ?",
                    vals,
                )

    # ------------------------------------------------------------------
    # Smart Rolling Batch Selection (Mac mini 55 GiB Disk Guard)
    # ------------------------------------------------------------------

    def claim_next_batch(
        self,
        *,
        batch_size: int = 6,
        max_parts_per_batch: int = 10,
        start_ep: Optional[int] = None,
        end_ep: Optional[int] = None,
        only_eps: Optional[Sequence[int]] = None,
        prefer_non_mkv: bool = False,
    ) -> Tuple[Optional[str], List[EpisodeRecord]]:
        """Select the next rolling batch while enforcing crash recovery & MKV concurrency=1.

        Priority order:
          1. Crash-recovered in-flight episodes (``downloaded/shifted/applied/verified/uploaded``)
             so unfinished local artifacts are uploaded and cleaned BEFORE downloading new ones!
          2. When ``prefer_non_mkv=True`` (Gentle home-Wi-Fi window 18:00-04:00), prioritizes
             lightweight ~85 MB pre-extracted ``.m4a`` episodes (retries then pending) BEFORE
             pulling heavy 1.4-3.3 GB Netflix MKVs; falls back to MKVs only if none remain.
          3. Otherwise (Turbo window 04:00-18:00), processes retries then pending in episode
             order while strictly keeping ``needs_mkv_extract=1`` at concurrency=1.
        """
        only_set = set(int(x) for x in only_eps) if only_eps else None

        def _filter(recs: List[EpisodeRecord]) -> List[EpisodeRecord]:
            if only_set is None:
                return recs
            return [r for r in recs if r.b_ep in only_set]

        def _pack_regular(cands: List[EpisodeRecord], max_bs: int) -> List[EpisodeRecord]:
            packed: List[EpisodeRecord] = []
            acc_parts = 0
            for r in cands:
                if r.needs_mkv_extract:
                    break
                n_parts = max(1, len(r.a_eps))
                if packed and (len(packed) >= max_bs or acc_parts + n_parts > max_parts_per_batch):
                    break
                packed.append(r)
                acc_parts += n_parts
            return packed

        with self._lock:
            # 1. Resume any in-flight episodes first (never leave stale work dirs uncleaned!)
            in_flight = _filter(self.list_episodes(states=IN_FLIGHT_STATES, start_ep=start_ep, end_ep=end_ep))
            if in_flight:
                first_bid = in_flight[0].batch_id
                if first_bid:
                    chosen = [r for r in in_flight if r.batch_id == first_bid]
                    return first_bid, chosen
                chosen = in_flight[:batch_size]
                bid = self._create_batch([r.b_ep for r in chosen])
                return bid, [self.get_episode(r.b_ep) for r in chosen if self.get_episode(r.b_ep)]

            retries = _filter(self.list_episodes(states=("retry_or_review",), start_ep=start_ep, end_ep=end_ep))
            pending = _filter(self.list_episodes(states=("pending",), start_ep=start_ep, end_ep=end_ep))

            # 2. Gentle-window mode: exhaust lightweight non-MKV episodes before touching 1.4-3.3 GB MKVs
            if prefer_non_mkv:
                non_mkv_retries = [r for r in retries if not r.needs_mkv_extract]
                if non_mkv_retries:
                    chosen = _pack_regular(non_mkv_retries, min(batch_size, 3))
                    bid = self._create_batch([r.b_ep for r in chosen])
                    return bid, [self.get_episode(r.b_ep) for r in chosen if self.get_episode(r.b_ep)]

                non_mkv_pending = [r for r in pending if not r.needs_mkv_extract]
                if non_mkv_pending:
                    chosen = _pack_regular(non_mkv_pending, batch_size)
                    bid = self._create_batch([r.b_ep for r in chosen])
                    return bid, [self.get_episode(r.b_ep) for r in chosen if self.get_episode(r.b_ep)]

            # 3. Normal / fallback retry queue (MKV concurrency=1)
            if retries:
                chosen = [retries[0]] if retries[0].needs_mkv_extract else _pack_regular(retries, min(batch_size, 3))
                bid = self._create_batch([r.b_ep for r in chosen])
                return bid, [self.get_episode(r.b_ep) for r in chosen if self.get_episode(r.b_ep)]

            # 4. Normal / fallback pending queue (MKV concurrency=1)
            if not pending:
                return None, []

            if pending[0].needs_mkv_extract:
                chosen = [pending[0]]
            else:
                chosen = _pack_regular(pending, batch_size)

            bid = self._create_batch([r.b_ep for r in chosen])
            return bid, [self.get_episode(r.b_ep) for r in chosen if self.get_episode(r.b_ep)]

    def _create_batch(self, ep_list: Sequence[int]) -> str:
        now = _utc_now()
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        lo, hi = min(ep_list), max(ep_list)
        base_id = f"batch_{ts}_EP{lo:04d}-{hi:04d}"
        batch_id = base_id
        suffix = 1
        with self._lock:
            with self._conn:
                while self._conn.execute("SELECT 1 FROM batches WHERE batch_id = ?", (batch_id,)).fetchone():
                    suffix += 1
                    batch_id = f"{base_id}_{suffix}"
                self._conn.execute(
                    "INSERT INTO batches (batch_id, ep_list_json, status, created_at) VALUES (?, ?, 'running', ?)",
                    (batch_id, json.dumps(list(ep_list)), now),
                )
                for ep in ep_list:
                    self._conn.execute(
                        "UPDATE episodes SET batch_id = ?, updated_at = ? WHERE b_ep = ?",
                        (batch_id, now, ep),
                    )
        return batch_id

    def finish_batch(
        self,
        batch_id: str,
        *,
        status: str = "completed",
        peak_work_mb: float = 0.0,
        git_committed: bool = False,
    ) -> None:
        now = _utc_now()
        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE batches
                    SET status = ?, peak_work_mb = MAX(COALESCE(peak_work_mb, 0), ?),
                        git_committed = ?, finished_at = ?
                    WHERE batch_id = ?
                    """,
                    (status, round(peak_work_mb, 2), 1 if git_committed else 0, now, batch_id),
                )

    # ------------------------------------------------------------------
    # Summary & Reporting
    # ------------------------------------------------------------------

    def get_summary(self) -> Dict[str, Any]:
        with self._lock:
            state_counts: Dict[str, int] = {s: 0 for s in VALID_STATES}
            for row in self._conn.execute("SELECT state, COUNT(*) AS c FROM episodes GROUP BY state"):
                state_counts[row["state"]] = int(row["c"])

            tier_counts: Dict[str, int] = {"A": 0, "B": 0, "C": 0}
            for row in self._conn.execute(
                "SELECT tier, COUNT(*) AS c FROM episodes WHERE tier IS NOT NULL GROUP BY tier"
            ):
                tier_counts[row["tier"]] = int(row["c"])

            ref_counts: Dict[str, int] = {}
            for row in self._conn.execute(
                "SELECT COALESCE(refinement_method, 'none') AS m, COUNT(*) AS c "
                "FROM episodes WHERE state IN ('verified', 'uploaded', 'cleaned') GROUP BY m"
            ):
                ref_counts[row["m"]] = int(row["c"])

            total = sum(state_counts.values())
            done = state_counts["cleaned"] + state_counts["skipped_no_source"]
            needs_mbp = self.list_episodes(states=("needs_mbp",))
            tier_b_rows = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT b_ep, title_cn, state, tier, valid_rate, tw_median_lag_ms, error_reason "
                    "FROM episodes WHERE tier = 'B' ORDER BY b_ep"
                )
            ]

        return {
            "updated_at": _utc_now(),
            "total_episodes": total,
            "completed_or_skipped": done,
            "completion_pct": round((100.0 * done / total), 2) if total else 0.0,
            "states": state_counts,
            "tiers": tier_counts,
            "refinement_methods": ref_counts,
            "needs_mbp": [
                {
                    "b_ep": r.b_ep,
                    "a_eps": r.a_eps,
                    "title": r.title_cn,
                    "retry_count": r.retry_count,
                    "error_reason": r.error_reason,
                }
                for r in needs_mbp
            ],
            "tier_b_review": tier_b_rows,
        }

    def export_progress_snapshot(
        self,
        json_path: str,
        md_path: Optional[str] = None,
        *,
        tier_csv_path: Optional[str] = None,
        tier_md_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Write lightweight Git-trackable JSON, progress MD, and 3-tier review CSV/MD reports."""
        summary = self.get_summary()
        os.makedirs(os.path.dirname(os.path.abspath(json_path)), exist_ok=True)
        tmp = json_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, json_path)

        if md_path:
            st = summary["states"]
            tr = summary["tiers"]
            lines = [
                "# Phase 2 Mac mini 批处理进度快照",
                "",
                f"> 更新时间：`{summary['updated_at']}` | 进度：**`{summary['completed_or_skipped']} / {summary['total_episodes']}` ({summary['completion_pct']}%)**",
                "",
                "## 状态分布",
                f"- `cleaned`: **{st['cleaned']}** | `uploaded`: {st['uploaded']} | `verified`: {st['verified']} | `pending`: {st['pending']}",
                f"- `retry_or_review`: {st['retry_or_review']} | `needs_mbp`: **{st['needs_mbp']}** | `skipped_no_source`: {st['skipped_no_source']}",
                f"- 质量分级：Tier A **`{tr['A']}`** / Tier B `{tr['B']}` / Tier C `{tr['C']}`",
                "",
            ]
            if summary["needs_mbp"]:
                lines.append("## 待 MBP 人工/AI 排查队列 (`needs_mbp`)")
                lines.append("| B日集号 | A源集号 | 标题 | 重试次数 | 失败原因 |")
                lines.append("| :--- | :---: | :--- | :---: | :--- |")
                for item in summary["needs_mbp"]:
                    lines.append(
                        f"| EP{item['b_ep']:04d} | `{item['a_eps']}` | {item['title']} | {item['retry_count']} | {item['error_reason'] or ''} |"
                    )
                lines.append("")
            with open(md_path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")

        # Export complete 3-tier graded review ledger (CSV for Excel/Numbers + Markdown grouped by C/B/A)
        all_done = [
            r for r in self.list_episodes()
            if r.tier is not None or r.state in ("needs_mbp", "cleaned", "uploaded", "verified", "skipped_no_source")
        ]
        if tier_csv_path:
            os.makedirs(os.path.dirname(os.path.abspath(tier_csv_path)), exist_ok=True)
            with open(tier_csv_path, "w", encoding="utf-8-sig", newline="") as cf:
                w = csv.writer(cf)
                w.writerow([
                    "B日集号", "A源集号", "标题", "质量分档(Tier)", "状态",
                    "精修算法", "调速系数", "Sushi有效率(%)", "B日时长(s)", "时长误差(s)",
                    "A日回环延迟(ms)", "L1原版直检(ms)", "最终直检(ms)", "漂移(ms)",
                    "B日音轨来源", "重试次数", "说明/校对备注", "上传时间",
                ])
                for r in all_done:
                    w.writerow([
                        f"EP{r.b_ep:04d}",
                        ",".join(str(x) for x in r.a_eps),
                        r.title_cn,
                        r.tier or "-",
                        r.state,
                        r.refinement_method or "-",
                        f"{r.refinement_speed_ratio:.6f}",
                        f"{r.valid_rate * 100:.1f}" if r.valid_rate is not None else "",
                        f"{r.dur_b:.2f}" if r.dur_b is not None else "",
                        f"{r.dur_err:.3f}" if r.dur_err is not None else "",
                        f"{r.rt_median_abs_lag_ms:.1f}" if r.rt_median_abs_lag_ms is not None else "",
                        f"{r.l1_tw_median_lag_ms:+.1f}" if r.l1_tw_median_lag_ms is not None else "",
                        f"{r.tw_median_lag_ms:+.1f}" if r.tw_median_lag_ms is not None else "",
                        f"{r.tw_drift_ms:+.1f}" if r.tw_drift_ms is not None else "",
                        r.b_jp_source_mode or "",
                        r.retry_count,
                        r.error_reason or r.notes or "",
                        r.uploaded_at or "",
                    ])

        if tier_md_path:
            os.makedirs(os.path.dirname(os.path.abspath(tier_md_path)), exist_ok=True)
            tier_c = [r for r in all_done if r.tier == "C" or r.state == "needs_mbp"]
            tier_b = [r for r in all_done if r.tier == "B" and r.state != "needs_mbp"]
            tier_a = [r for r in all_done if r.tier == "A"]
            tlines = [
                "# 柯南全集三档质量分类校对总表（tier_report.md）",
                "",
                f"> 更新时间：`{summary['updated_at']}` | 已处理 **`{len(tier_a) + len(tier_b) + len(tier_c)}`** 集："
                f" **Tier A（优）`{len(tier_a)}`** / **Tier B（建议抽检）`{len(tier_b)}`** / **Tier C（异常阻断）`{len(tier_c)}`**",
                "",
            ]

            def _append_group(heading: str, rows: List[EpisodeRecord]) -> None:
                tlines.append(heading)
                if not rows:
                    tlines.append("_暂无_\n")
                    return
                tlines.append("| B日集号 | A源 | 标题 | 状态 | 方案 | 有效率 | 回环(ms) | L1→最终直检(ms) | 备注 |")
                tlines.append("| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |")
                for r in rows:
                    vr = f"{r.valid_rate*100:.1f}%" if r.valid_rate is not None else "N/A"
                    rt = f"{r.rt_median_abs_lag_ms:.1f}" if r.rt_median_abs_lag_ms is not None else "N/A"
                    l1s = f"{r.l1_tw_median_lag_ms:+.0f}" if r.l1_tw_median_lag_ms is not None else "-"
                    fns = f"{r.tw_median_lag_ms:+.0f}" if r.tw_median_lag_ms is not None else "-"
                    meth = r.refinement_method or "-"
                    if abs(r.refinement_speed_ratio - 1.0) > 1e-5:
                        meth += " (24→23.976)"
                    note = (r.error_reason or r.notes or "").replace("|", "/")
                    tlines.append(
                        f"| EP{r.b_ep:04d} | `{r.a_eps}` | {r.title_cn} | `{r.state}` | `{meth}` | {vr} | {rt} | {l1s} → **{fns}** | {note} |"
                    )
                tlines.append("")

            _append_group(f"## 1. Tier C — 异常阻断 / 待 MBP 排查（{len(tier_c)} 集）", tier_c)
            _append_group(f"## 2. Tier B — 已上传但建议抽检（{len(tier_b)} 集）", tier_b)
            _append_group(f"## 3. Tier A — 自动达标（{len(tier_a)} 集）", tier_a)
            with open(tier_md_path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(tlines) + "\n")

        return summary
