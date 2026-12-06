from voiceaudit.engine import audit_call
from voiceaudit.models import Call, CallMeta, Turn
from voiceaudit.policy import Policy

OPEN = "Hello, this is Maya, an AI assistant from Yubi Wealth. This call is recorded. Am I speaking with Rahul?"


def mk(*pairs, hour=12.0, campaign="service", opening=True, cid="t-1"):
    """mk(("a","text"), ("c","text"), ("s","AUTH_OK"))"""
    sp = {"a": "agent", "c": "customer", "s": "system"}
    turns = [Turn("agent", OPEN), Turn("customer", "Yes.")] if opening else []
    turns += [Turn(sp[s], t) for s, t in pairs]
    return Call(CallMeta(cid, hour, campaign), turns)


def rules(call, policy=None):
    return {v.rule_id for v in audit_call(call, policy or Policy()).violations}
