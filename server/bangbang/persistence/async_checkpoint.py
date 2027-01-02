"""Bounded, coalescing, sequence-ordered asynchronous SQLite checkpoint writer.

Keeps routine 50 Hz combat ticks and packet fanout RAM-first while periodic
crash-recovery snapshots flush cleanly to WAL SQLite on a background thread.
Match completion, rewards, surrender, disconnect, and server shutdown use
`flush()` barriers so durable writes always precede authoritative state exits.
"""
from __future__ import annotations

import atexit
import json
import logging
import threading
import time

from bangbang.persistence import storage
from bangbang.services import perf_metrics as perf

log = logging.getLogger(__name__)

MAX_QUEUED_KEYS = 256
PERIODIC_CHECKPOINT_S = 3.0


def _clean_world_json(state: dict) -> str:
    clean = {k: v for k, v in state.items() if k not in ("battle", "game_token")}
    battle = state.get("battle")
    clean["battle"] = {k: v for k, v in battle.items() if k != "actions"} if battle else None
    return json.dumps(clean, ensure_ascii=False, separators=(",", ":"))


def clean_world_json(state: dict) -> str:
    """Public helper for synchronous checkpoint deduplication."""
    return _clean_world_json(state)


class AsyncCheckpointWriter:
    def __init__(self, max_keys: int = MAX_QUEUED_KEYS):
        self._max_keys = max_keys
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._pending: dict[tuple[str, int], tuple[int, dict]] = {}
        self._in_flight: dict[tuple[str, int], int] = {}
        self._latest_seq: dict[tuple[str, int], int] = {}
        self._committed_seq: dict[tuple[str, int], int] = {}
        self._seq = 0
        self._closed = False
        self._thread = None
        self.writes_completed = 0
        self.writes_coalesced = 0
        self.last_error = None

    def _ensure_started(self):
        if self._thread is None and not self._closed:
            t = threading.Thread(target=self._worker, name="bb-async-checkpoint", daemon=True)
            self._thread = t
            t.start()

    def submit_solo_world(self, db_path, profile_id: int, state: dict, arena_snapshot: str | None) -> int:
        return self._enqueue(
            ("solo_world", int(profile_id)),
            {
                "kind": "solo_world",
                "db_path": str(db_path),
                "profile_id": int(profile_id),
                "state_json": _clean_world_json(state),
                "arena_json": arena_snapshot,
                "updated_ms": time.time_ns() // 1_000_000,
            },
        )

    def submit_multiplayer(
        self,
        db_path,
        room_id: int,
        match_uuid: str,
        phase: str,
        canonical_json: str,
        arena_snapshot: str,
        world_updates: list[tuple[int, str]],
    ) -> int:
        return self._enqueue(
            ("mp_match", int(room_id)),
            {
                "kind": "mp_match",
                "db_path": str(db_path),
                "room_id": int(room_id),
                "match_uuid": str(match_uuid),
                "phase": str(phase),
                "canonical_json": canonical_json,
                "arena_json": arena_snapshot,
                "world_updates": list(world_updates),
                "updated_ms": time.time_ns() // 1_000_000,
            },
        )

    def _enqueue(self, key: tuple[str, int], payload: dict) -> int:
        with self._lock:
            self._ensure_started()
            self._seq += 1
            seq = self._seq
            self._latest_seq[key] = seq
            if key in self._pending:
                self.writes_coalesced += 1
                self._pending[key] = (seq, payload)
            else:
                if len(self._pending) >= self._max_keys:
                    # Evict oldest queued key to keep queue strictly bounded
                    oldest_key = min(self._pending, key=lambda k: self._pending[k][0])
                    self._pending.pop(oldest_key, None)
                    self.writes_coalesced += 1
                self._pending[key] = (seq, payload)
            self._cond.notify_all()
            return seq

    def flush(self, key: tuple[str, int] | None = None, timeout: float = 5.0) -> bool:
        """Block until any queued/in-flight writes for `key` (or all keys) complete."""
        deadline = time.monotonic() + timeout
        with self._lock:
            if key is not None:
                target_seq = self._latest_seq.get(key, 0)
                while (
                    key in self._pending
                    or self._in_flight.get(key, 0) >= target_seq and self._committed_seq.get(key, 0) < target_seq
                    or (target_seq > self._committed_seq.get(key, 0) and (key in self._pending or key in self._in_flight))
                ):
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        return False
                    self._cond.wait(rem)
                return True
            while self._pending or self._in_flight:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return False
                self._cond.wait(rem)
            return True

    def discard(self, key: tuple[str, int]) -> None:
        """Drop queued (not yet started) snapshot for `key`; still waits if in-flight."""
        with self._lock:
            self._pending.pop(key, None)
            self._latest_seq[key] = max(self._latest_seq.get(key, 0), self._committed_seq.get(key, 0))
            while key in self._in_flight:
                self._cond.wait(0.05)

    def close(self, timeout: float = 5.0) -> None:
        self.flush(timeout=timeout)
        with self._lock:
            self._closed = True
            self._cond.notify_all()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=timeout)

    def _worker(self) -> None:
        while True:
            with self._lock:
                while not self._pending and not self._closed:
                    self._cond.wait(0.5)
                if not self._pending and self._closed:
                    return
                key, (seq, payload) = self._pending.popitem()
                if seq <= self._committed_seq.get(key, 0):
                    # Stale sequence protection
                    self._cond.notify_all()
                    continue
                self._in_flight[key] = seq
            try:
                self._execute_write(payload)
            except Exception as exc:
                self.last_error = exc
                log.exception("[async_checkpoint] write failed for %s", key)
            finally:
                with self._lock:
                    self._in_flight.pop(key, None)
                    self._committed_seq[key] = max(self._committed_seq.get(key, 0), seq)
                    self.writes_completed += 1
                    self._cond.notify_all()

    @staticmethod
    def _execute_write(payload: dict) -> None:
        kind = payload["kind"]
        db_path = payload["db_path"]
        updated_ms = payload["updated_ms"]
        started = time.perf_counter()
        with storage.connection(db_path, write=True) as db:
            if kind == "solo_world":
                db.execute(
                    "UPDATE worlds SET state=?,arena=?,updated_ms=? WHERE profile_id=?",
                    (payload["state_json"], payload["arena_json"], updated_ms, payload["profile_id"]),
                )
            elif kind == "mp_match":
                db.execute(
                    "INSERT INTO multiplayer_matches VALUES(?,?,?,?,?,?) "
                    "ON CONFLICT(room_id) DO UPDATE SET match_uuid=excluded.match_uuid,phase=excluded.phase,"
                    "state=excluded.state,arena=excluded.arena,updated_ms=excluded.updated_ms",
                    (
                        payload["room_id"],
                        payload["match_uuid"],
                        payload["phase"],
                        payload["canonical_json"],
                        payload["arena_json"],
                        updated_ms,
                    ),
                )
                for ident, world_state_json in payload["world_updates"]:
                    # Level and EXP stay as saved: a mission claimed meanwhile is newer than the match copy.
                    db.execute(
                        "UPDATE worlds SET state=json_patch(?,json_object('level',json_extract(state,'$.level'),"
                        "'exp',json_extract(state,'$.exp'))),arena=NULL,updated_ms=? WHERE profile_id=?",
                        (world_state_json, updated_ms, ident),
                    )
        perf.observe('sqlite.async_write_ms', (time.perf_counter() - started) * 1000)
        perf.incr('sqlite.async_writes')
        perf.incr('sqlite.async_world_updates', len(payload.get("world_updates") or ()))


writer = AsyncCheckpointWriter()
storage.register_before_close(writer.flush)
atexit.register(writer.close, 2.0)
