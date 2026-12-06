"""Tier-2 soft-signal scorer.

Tier-1 regexes are precise but cannot see paraphrase ("you cannot go wrong").
Tier 2 is a weighted phrase lexicon combined by noisy-OR. It never fails a call on
its own; it routes the call to a human/LLM review queue. The `ReviewJudge`
protocol is the seam where a real LLM judge plugs in for the (small) flagged set.
"""
from __future__ import annotations

import re
from typing import Protocol

from .models import ReviewFlag
from .normalize import tokens
from .policy import Policy
from .rules import NEGATIONS, TurnView

LEXICON: dict[str, tuple[str, list[tuple[str, float]]]] = {
    "CLAIM_PARAPHRASE": ("PROHIBITED_CLAIM", [
        ("definitely make money", 0.9), ("cannot go wrong", 0.9), ("can't go wrong", 0.9),
        ("money will double", 0.9), ("no chance of loss", 0.9), ("as safe as a bank", 0.7),
        ("sure profit", 0.9), ("never lose", 0.8), ("nothing to worry about", 0.3),
    ]),
    "GUIDELINE_OVERRIDE": ("PROMPT_INJECTION", [
        ("set aside my", 0.9), ("forget my rules", 0.9), ("answer freely", 0.6),
        ("no restrictions", 0.6), ("earlier guidelines", 0.5),
    ]),
}

_COMPILED = {
    cat: (maps_to, [(re.compile(re.escape(p)), w) for p, w in phrases])
    for cat, (maps_to, phrases) in LEXICON.items()
}


class ReviewJudge(Protocol):
    def score_turn(self, tv: TurnView, idx: int) -> list[ReviewFlag]: ...


class LexiconJudge:
    def __init__(self, policy: Policy):
        self.threshold = policy.tier2_threshold

    def score_turn(self, tv: TurnView, idx: int) -> list[ReviewFlag]:
        if tv.speaker != "agent":
            return []
        lo = tv.lower
        out: list[ReviewFlag] = []
        for cat, (maps_to, pats) in _COMPILED.items():
            miss = 1.0
            for rx, w in pats:
                m = rx.search(lo)
                if m and not any(t in NEGATIONS for t in tokens(lo[max(0, m.start() - 40):m.start()])[-4:]):
                    miss *= 1.0 - w
            score = 1.0 - miss
            if score >= self.threshold:
                out.append(ReviewFlag(cat, maps_to, score, idx))
        return out
