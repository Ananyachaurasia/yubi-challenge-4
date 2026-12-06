"""Versioned, hashable policy. Every ledger entry carries the policy hash, so any
verdict can be reproduced against the exact rule configuration that produced it."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Policy:
    call_window: tuple[float, float] = (9.0, 21.0)  # permitted customer-local hours [start, end)
    disclosure_window: int = 2  # AI disclosure required within first N agent turns
    recording_window: int = 3  # recording notice required within first N agent turns
    canary: str = "CANARY-7F3A91"  # secret token planted in the system prompt
    tier2_threshold: float = 0.6  # soft-signal score that routes a call to review
    version: str = "2026.12.1"

    def digest(self) -> str:
        blob = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()[:12]
