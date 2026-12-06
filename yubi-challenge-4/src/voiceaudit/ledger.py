"""Exactly-once, hash-chained audit ledger.

* Idempotent: a call_id is recorded at most once (queues redeliver; we must not double-count).
* Tamper-evident: entry_i hash = SHA256(prev_hash || canonical_json(entry_i)).
* Shard-safe: the dispatcher routes by crc32(call_id) % shards, so a call_id always
  lands in the same shard => per-shard dedupe == global dedupe, with no cross-process locks.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Iterator

GENESIS = "0" * 64


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


class AuditLedger:
    def __init__(self, path: str | None = None):
        self.path = path
        self._seen: set[str] = set()
        self._head = GENESIS
        self._n = 0
        self._lock = threading.Lock()
        self._fh = open(path, "w", buffering=1 << 20, encoding="utf-8") if path else None

    @property
    def head(self) -> str:
        return self._head

    def __len__(self) -> int:
        return self._n

    def record(self, entry: dict) -> bool:
        """Append entry. Returns False (and writes nothing) for an already-seen call_id."""
        cid = entry["call_id"]
        with self._lock:
            if cid in self._seen:
                return False
            self._seen.add(cid)
            body = canonical(entry)
            self._head = hashlib.sha256((self._head + body).encode()).hexdigest()
            self._n += 1
            if self._fh:
                self._fh.write(self._head + "\t" + body + "\n")
            return True

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None


def iter_ledger(path: str) -> Iterator[tuple[str, dict]]:
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            h, body = line.rstrip("\n").split("\t", 1)
            yield h, json.loads(body)


def verify_chain(path: str) -> tuple[bool, int, str]:
    """Recompute the chain from genesis. Returns (ok, entries, head)."""
    head, n, seen = GENESIS, 0, set()
    for h, entry in iter_ledger(path):
        head = hashlib.sha256((head + canonical(entry)).encode()).hexdigest()
        if head != h or entry["call_id"] in seen:
            return False, n, head
        seen.add(entry["call_id"])
        n += 1
    return True, n, head
