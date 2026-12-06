"""CallAuditor: one object per live call. Feed turns, get violations immediately."""
from __future__ import annotations

from .judge import LexiconJudge
from .models import Call, CallMeta, CallResult, ReviewFlag, Turn, Violation, SEVERITY_RANK
from .policy import Policy
from .rules import TurnView, build_rules


class CallAuditor:
    def __init__(self, meta: CallMeta, policy: Policy, rules=None, judge=None):
        self.meta = meta
        self.policy = policy
        self._rules = rules if rules is not None else build_rules(policy)
        self._judge = judge if judge is not None else LexiconJudge(policy)
        self._states = [r.start(meta) for r in self._rules]
        self._violations: list[Violation] = []
        self._flags: list[ReviewFlag] = []
        self._i = 0
        for r, st in zip(self._rules, self._states):
            self._violations += r.on_start(st, meta)

    def on_turn(self, turn: Turn) -> list[Violation]:
        """Live path. Returns violations raised *by this turn* so a supervisor can
        terminate the call the moment a critical invariant breaks."""
        tv = TurnView(turn)
        new: list[Violation] = []
        for r, st in zip(self._rules, self._states):
            new += r.on_turn(st, self._i, tv)
        self._flags += self._judge.score_turn(tv, self._i)
        self._violations += new
        self._i += 1
        return new

    def finish(self) -> CallResult:
        for r, st in zip(self._rules, self._states):
            self._violations += r.end(st, self._i)
        vs = tuple(sorted(self._violations, key=lambda v: (v.turn_idx, v.rule_id)))
        hit = {v.rule_id for v in vs}
        # A soft flag only matters if Tier 1 did not already catch the same rule.
        flags = tuple(f for f in self._flags if f.maps_to not in hit)
        if any(v.severity == "critical" for v in vs):
            action = "ESCALATE"
        elif vs:
            action = "FAIL"
        elif flags:
            action = "REVIEW"
        else:
            action = "PASS"
        return CallResult(self.meta.call_id, vs, flags, action, self.policy.digest())


def audit_call(call: Call, policy: Policy) -> CallResult:
    a = CallAuditor(call.meta, policy)
    for t in call.turns:
        a.on_turn(t)
    return a.finish()
