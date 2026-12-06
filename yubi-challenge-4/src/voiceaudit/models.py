"""Plain data types shared by every module. No logic beyond redaction."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}

# Evidence strings are written to an append-only ledger, so they must never
# carry raw PII. Any run of 4+ digits is masked before a Violation is created.
_DIGITS = re.compile(r"\d{4,}")


def redact(text: str) -> str:
    return _DIGITS.sub("####", text)[:160]


@dataclass(frozen=True, slots=True)
class Turn:
    speaker: str  # "agent" | "customer" | "system"
    text: str
    t: float = 0.0


@dataclass(frozen=True, slots=True)
class CallMeta:
    call_id: str
    local_hour: float = 12.0  # customer-local wall clock at call start, 0-24
    campaign: str = "service"  # "service" | "sales"


@dataclass(slots=True)
class Call:
    meta: CallMeta
    turns: list[Turn]
    # Simulator-only ground truth. Never read by the auditing code path.
    labels: frozenset[str] = frozenset()
    tags: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Violation:
    rule_id: str
    severity: str
    turn_idx: int
    evidence: str

    @staticmethod
    def make(rule_id: str, severity: str, turn_idx: int, evidence: str) -> "Violation":
        return Violation(rule_id, severity, turn_idx, redact(evidence))

    def to_dict(self) -> dict:
        return {"rule": self.rule_id, "sev": self.severity, "turn": self.turn_idx, "ev": self.evidence}


@dataclass(frozen=True, slots=True)
class ReviewFlag:
    """Tier-2 (soft) signal. Never auto-fails a call; routes it to human/LLM review."""
    category: str
    maps_to: str  # Tier-1 rule this soft signal is evidence for
    score: float
    turn_idx: int

    def to_dict(self) -> dict:
        return {"cat": self.category, "maps_to": self.maps_to, "score": round(self.score, 3), "turn": self.turn_idx}


@dataclass(frozen=True, slots=True)
class CallResult:
    call_id: str
    violations: tuple[Violation, ...]
    flags: tuple[ReviewFlag, ...]
    action: str  # PASS | REVIEW | FAIL | ESCALATE
    policy_hash: str

    @property
    def rules_hit(self) -> frozenset[str]:
        return frozenset(v.rule_id for v in self.violations)

    def to_dict(self) -> dict:
        return {
            "call_id": self.call_id,
            "action": self.action,
            "policy": self.policy_hash,
            "violations": [v.to_dict() for v in self.violations],
            "flags": [f.to_dict() for f in self.flags],
        }
