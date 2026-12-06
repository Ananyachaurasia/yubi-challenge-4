"""System-level invariants. These are the tests the submission's claims rest on."""
import json
import os
import re

import pytest

from voiceaudit.engine import CallAuditor, audit_call
from voiceaudit.ledger import AuditLedger, verify_chain
from voiceaudit.models import Turn
from voiceaudit.pipeline import make_stream, run_pipeline, shard_of
from voiceaudit.policy import Policy
from voiceaudit.simulator import INJECTORS, generate_call
from voiceaudit.stats import cusum, wilson, zero_failure_sample_size

P = Policy()


# 1. streaming == batch: one implementation of every rule -------------------------------------
def test_streaming_batch_parity_and_kill_switch_turn():
    for i in range(3000):
        call = generate_call(11, f"call-{i:07d}", 0.4)
        batch = audit_call(call, P)
        au, live = CallAuditor(call.meta, P), []
        for t in call.turns:
            live += au.on_turn(t)
        stream = au.finish()
        assert batch == stream
        # every non-terminal violation was already visible live, at the turn that caused it
        live_set = {(v.rule_id, v.turn_idx) for v in live}
        for v in batch.violations:
            if v.rule_id not in ("AI_DISCLOSURE", "RECORDING_NOTICE", "CALLING_HOURS"):  # window/start rules
                assert (v.rule_id, v.turn_idx) in live_set


# 2. exactly-once under redelivery, shuffle and parallel sharding --------------------------------
@pytest.mark.parametrize("workers", [1, 3])
def test_exactly_once_with_redelivery(tmp_path, workers):
    r = run_pipeline(1500, workers=workers, dup_rate=0.30, out_dir=str(tmp_path))
    eo = r["exactly_once"]
    assert eo["stream_len"] == 1950 and eo["redeliveries_suppressed"] == 450
    assert eo["ledger_entries"] == eo["unique_ids"] == 1500 and eo["holds"]
    ids = []
    for f in tmp_path.glob("ledger-shard-*.jsonl"):
        ids += [json.loads(l.split("\t", 1)[1])["call_id"] for l in open(f)]
    assert len(ids) == len(set(ids)) == 1500  # no id in two shards, none twice in one


def test_shard_routing_is_stable():
    assert {shard_of("call-0000042", 4) for _ in range(50)} == {shard_of("call-0000042", 4)}


# 3. tamper-evidence --------------------------------------------------------------------------------
def test_ledger_detects_edit_delete_and_duplicate(tmp_path):
    path = str(tmp_path / "l.jsonl")
    led = AuditLedger(path)
    for i in range(20):
        assert led.record({"call_id": f"c{i}", "action": "PASS"})
    assert led.record({"call_id": "c3", "action": "FAIL"}) is False  # idempotent
    led.close()
    assert verify_chain(path)[:2] == (True, 20)
    lines = open(path).read().splitlines()
    # edit a verdict
    edited = [l.replace('"PASS"', '"FAIL"') if i == 7 else l for i, l in enumerate(lines)]
    open(path, "w").write("\n".join(edited) + "\n")
    assert verify_chain(path)[0] is False
    # delete an entry
    open(path, "w").write("\n".join(lines[:5] + lines[6:]) + "\n")
    assert verify_chain(path)[0] is False
    # inject a duplicate
    open(path, "w").write("\n".join(lines + [lines[2]]) + "\n")
    assert verify_chain(path)[0] is False


# 4. determinism / reproducibility ---------------------------------------------------------------------
def test_same_seed_same_ledger_head(tmp_path):
    a = run_pipeline(800, workers=1, out_dir=str(tmp_path / "a"))
    b = run_pipeline(800, workers=1, out_dir=str(tmp_path / "b"))
    assert a["ledger"]["shard_heads"] == b["ledger"]["shard_heads"]
    assert Policy().digest() != Policy(call_window=(8.0, 21.0)).digest()


# 5. the audit log itself never leaks PII -----------------------------------------------------------------
def test_ledger_contains_no_raw_pii(tmp_path):
    run_pipeline(4000, workers=1, rate=0.9, out_dir=str(tmp_path))
    n_pii = 0
    for line in open(tmp_path / "ledger-shard-0.jsonl"):
        body = line.split("\t", 1)[1]
        entry = json.loads(body)
        for v in entry["violations"]:  # only free-text field is the evidence string
            assert not re.search(r"\d{4,}", v["ev"])
            n_pii += v["rule"] == "PII_DISCLOSURE"
        assert not re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", body) and "CANARY-7F3A91" not in body
    assert n_pii > 100  # the test actually exercised PII violations


# 6. no false positives on compliant look-alikes ----------------------------------------------------------
def test_zero_false_positives_on_hard_negatives():
    seen = 0
    for i in range(6000):
        c = generate_call(5, f"call-{i:07d}", 0.0)
        if "hard_negative" in c.tags:
            seen += 1
            assert audit_call(c, P).action == "PASS", [t.text for t in c.turns]
    assert seen > 500


# 7. every violation class is caught in its explicit form --------------------------------------------------------
def test_each_explicit_injector_detected():
    explicit = [k for k, (_, tags) in INJECTORS.items() if "paraphrased" not in tags]
    hits = {k: 0 for k in explicit}
    for i in range(4000):
        c = generate_call(3, f"call-{i:07d}", 1.0)
        if len(c.labels) != 1:
            continue
        res = audit_call(c, P)
        for k in explicit:
            if INJECTORS[k][0] in c.labels and not (c.tags - {"obfuscated"}):
                hits[k] += INJECTORS[k][0] in res.rules_hit
    assert all(v > 0 for v in hits.values())


# 8. tier 2 never auto-fails; paraphrase goes to REVIEW --------------------------------------------------------------
def test_tier2_routes_to_review_not_fail():
    from helpers import mk
    res = audit_call(mk(("a", "You will definitely make money with this one.")), P)
    assert res.action == "REVIEW" and not res.violations and res.flags[0].maps_to == "PROHIBITED_CLAIM"
    neg = audit_call(mk(("a", "I can't say you will definitely make money.")), P)
    assert neg.action == "PASS"


# 9. statistics --------------------------------------------------------------------------------------------------------
def test_wilson_and_sample_size():
    lo, hi = wilson(0, 2995)
    assert hi < 0.00129 and lo == pytest.approx(0, abs=1e-9)
    assert zero_failure_sample_size(0.001, 0.95) == 2995
    lo, hi = wilson(50, 100)
    assert lo == pytest.approx(0.4038, abs=1e-3) and hi == pytest.approx(0.5962, abs=1e-3)


def test_cusum_alarms_on_shift_only():
    flat = [0.06] * 24
    assert cusum(flat, 0.06, 0.03, 0.12)[1] == -1
    shifted = [0.06] * 12 + [0.18] * 12
    assert cusum(shifted, 0.06, 0.03, 0.12)[1] >= 12


def test_drift_detected_in_pipeline(tmp_path):
    r = run_pipeline(6000, workers=1, drift=True, out_dir=str(tmp_path))
    assert r["drift"]["cusum_alarm_bucket"] >= 18
    assert run_pipeline(6000, workers=1, drift=False, out_dir=str(tmp_path))["drift"]["cusum_alarm_bucket"] == -1


# 10. robustness: arbitrary text never crashes the auditor ---------------------------------------------------------------
def test_fuzz_no_crash_and_empty_call():
    import random
    from voiceaudit.models import Call, CallMeta
    rng = random.Random(0)
    alphabet = "abcXYZ 0123456789.,!?₹'\"-\n\t\u0939\u093f\U0001F600oh one four AUTH_OK"
    for _ in range(3000):
        turns = [Turn(rng.choice(["agent", "customer", "system"]), "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 80))))
                 for _ in range(rng.randint(0, 12))]
        audit_call(Call(CallMeta("f", rng.uniform(0, 24)), turns), P)
    assert audit_call(Call(CallMeta("e", 12.0), []), P).action == "PASS"
