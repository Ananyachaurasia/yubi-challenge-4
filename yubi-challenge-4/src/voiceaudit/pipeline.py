"""Sharded, exactly-once audit pipeline + evaluation against simulator ground truth."""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import random
import time
import zlib
from collections import Counter, defaultdict

from .engine import audit_call
from .ledger import AuditLedger, verify_chain
from .policy import Policy
from .simulator import generate_call
from .stats import cusum, percentile, wilson, zero_failure_sample_size

N_BUCKETS = 24  # "hours of the day" used for drift monitoring
RESERVOIR = 1000  # per-shard reservoir of PASS verdicts sent to the (simulated) oracle


def shard_of(call_id: str, shards: int) -> int:
    return zlib.crc32(call_id.encode()) % shards


def make_stream(n_calls: int, dup_rate: float, seed: int) -> list[str]:
    """At-least-once delivery: some call_ids arrive twice, order is shuffled."""
    rng = random.Random(seed)
    ids = [f"call-{i:07d}" for i in range(n_calls)]
    ids += rng.sample(ids, int(n_calls * dup_rate))
    rng.shuffle(ids)
    return ids


def _bucket(call_id: str, n_calls: int) -> int:
    return min(N_BUCKETS - 1, int(call_id.split("-")[1]) * N_BUCKETS // n_calls)


def _worker(args):
    shard, ids, seed, n_calls, rate, drift, out_dir, policy = args
    ledger = AuditLedger(os.path.join(out_dir, f"ledger-shard-{shard}.jsonl"))
    lat: list[int] = []
    t1 = defaultdict(lambda: [0, 0, 0])  # rule -> TP, FP, FN  (Tier 1 only)
    both = defaultdict(lambda: [0, 0, 0])  # Tier 1 + Tier 2 escalation
    tag_tot, tag_hit_t1, tag_hit_both = Counter(), Counter(), Counter()
    actions = Counter()
    buckets = [[0, 0] for _ in range(N_BUCKETS)]  # [flagged, total]
    reservoir: list[tuple[str, bool]] = []  # clean-verdict calls: (id, truly_clean)
    rrng = random.Random(shard)
    clean_seen = 0
    clean_missed = 0
    dups = 0
    n_audited = 0
    for cid in ids:
        b = _bucket(cid, n_calls)
        r_eff = min(0.9, rate * 3) if (drift and b >= 18) else rate
        call = generate_call(seed, cid, r_eff)
        t0 = time.perf_counter_ns()
        res = audit_call(call, policy)
        lat.append(time.perf_counter_ns() - t0)
        if not ledger.record(res.to_dict()):
            dups += 1
            continue
        n_audited += 1
        actions[res.action] += 1
        p1 = set(res.rules_hit)
        p2 = p1 | {f.maps_to for f in res.flags}
        truth = call.labels
        for rule in truth | p2:
            for store, pred in ((t1, p1), (both, p2)):
                if rule in pred and rule in truth:
                    store[rule][0] += 1
                elif rule in pred:
                    store[rule][1] += 1
                else:
                    store[rule][2] += 1
        if len(truth) == 1:  # subset recall only on single-violation calls, so subsets do not bleed into each other
            for tag in (call.tags - {"hard_negative"}) or {"explicit"}:
                tag_tot[tag] += 1
                tag_hit_t1[tag] += truth <= p1
                tag_hit_both[tag] += truth <= p2
        buckets[b][1] += 1
        buckets[b][0] += bool(p1)
        if res.action == "PASS":
            clean_seen += 1
            clean_missed += bool(truth)
            item = (cid, not truth)
            if len(reservoir) < RESERVOIR:
                reservoir.append(item)
            else:
                j = rrng.randrange(clean_seen)
                if j < RESERVOIR:
                    reservoir[j] = item
    ledger.close()
    ok, n, head = verify_chain(ledger.path)
    return {
        "shard": shard, "audited": n_audited, "dups": dups, "chain_ok": ok, "chain_n": n, "head": head,
        "lat": lat, "t1": dict(t1), "both": dict(both), "actions": dict(actions),
        "tag_tot": dict(tag_tot), "tag_t1": dict(tag_hit_t1), "tag_both": dict(tag_hit_both),
        "buckets": buckets, "reservoir": reservoir, "clean_seen": clean_seen, "clean_missed": clean_missed,
    }


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    return round(p, 4), round(r, 4), round(2 * p * r / (p + r), 4) if p + r else 0.0


def run_pipeline(n_calls=20000, workers=None, seed=1337, rate=0.06, dup_rate=0.05, drift=False,
                 out_dir="results", policy: Policy | None = None) -> dict:
    policy = policy or Policy()
    workers = workers or max(1, min(4, os.cpu_count() or 1))
    os.makedirs(out_dir, exist_ok=True)
    stream = make_stream(n_calls, dup_rate, seed)
    parts: list[list[str]] = [[] for _ in range(workers)]
    for cid in stream:
        parts[shard_of(cid, workers)].append(cid)
    jobs = [(s, parts[s], seed, n_calls, rate, drift, out_dir, policy) for s in range(workers)]
    t0 = time.perf_counter()
    if workers == 1:
        outs = [_worker(jobs[0])]
    else:
        with mp.get_context("spawn" if os.name == "nt" else "fork").Pool(workers) as pool:
            outs = pool.map(_worker, jobs)
    wall = time.perf_counter() - t0

    audited = sum(o["audited"] for o in outs)
    lat = sorted(x for o in outs for x in o["lat"])
    agg = {"t1": defaultdict(lambda: [0, 0, 0]), "both": defaultdict(lambda: [0, 0, 0])}
    for o in outs:
        for k in ("t1", "both"):
            for rule, v in o[k].items():
                for i in range(3):
                    agg[k][rule][i] += v[i]
    per_rule = {}
    for rule in sorted(set(agg["t1"]) | set(agg["both"])):
        a, b = agg["t1"][rule], agg["both"][rule]
        per_rule[rule] = {"tier1": dict(zip(("precision", "recall", "f1"), _prf(*a))),
                          "tier1+2": dict(zip(("precision", "recall", "f1"), _prf(*b))),
                          "support": a[0] + a[2]}
    tp, fp, fn = (sum(v[i] for v in agg["t1"].values()) for i in range(3))
    tp2, fp2, fn2 = (sum(v[i] for v in agg["both"].values()) for i in range(3))
    tag_tot, tag_t1, tag_both = Counter(), Counter(), Counter()
    actions = Counter()
    for o in outs:
        tag_tot.update(o["tag_tot"]); tag_t1.update(o["tag_t1"]); tag_both.update(o["tag_both"]); actions.update(o["actions"])
    subsets = {t: {"n": tag_tot[t], "recall_tier1": round(tag_t1[t] / tag_tot[t], 4),
                   "recall_tier1+2": round(tag_both[t] / tag_tot[t], 4)} for t in sorted(tag_tot)}

    # --- certification: sample Tier-1/2-clean calls, send to "oracle" (ground truth here; humans in prod)
    pool_ = [x for o in outs for x in o["reservoir"]]
    random.Random(seed).shuffle(pool_)
    m = len(pool_)
    misses = sum(1 for _, clean in pool_ if not clean)
    lo, hi = wilson(misses, m)
    clean_total = sum(o["clean_seen"] for o in outs)
    true_escape = sum(o["clean_missed"] for o in outs) / max(1, clean_total)
    # drift
    totals = [[0, 0] for _ in range(N_BUCKETS)]
    for o in outs:
        for i, (f, t) in enumerate(o["buckets"]):
            totals[i][0] += f; totals[i][1] += t
    rates = [f / t if t else 0.0 for f, t in totals]
    base = sum(rates[:12]) / 12
    series, alarm = cusum(rates, target=base, slack=base * 0.5, threshold=base * 2.0)

    ok_chain = all(o["chain_ok"] for o in outs)
    unique = sum(o["chain_n"] for o in outs)
    report = {
        "config": {"n_calls": n_calls, "stream_len": len(stream), "workers": workers, "seed": seed,
                   "violation_rate": rate, "redelivery_rate": dup_rate, "drift_injected": drift,
                   "policy_hash": policy.digest()},
        "throughput": {"audited_unique": audited, "wall_s": round(wall, 3),
                       "calls_per_s": round(audited / wall, 1),
                       "projected_100k_s": round(100000 / (audited / wall), 1),
                       "per_call_latency_us": {q: round(percentile(lat, v) / 1000, 1)
                                               for q, v in (("p50", .5), ("p99", .99), ("p99.9", .999))}},
        "exactly_once": {"stream_len": len(stream), "unique_ids": n_calls, "ledger_entries": unique,
                         "redeliveries_suppressed": sum(o["dups"] for o in outs),
                         "holds": unique == n_calls == audited},
        "ledger": {"all_chains_verify": ok_chain,
                   "shard_heads": [o["head"][:16] for o in sorted(outs, key=lambda o: o["shard"])]},
        "actions": dict(actions),
        "per_rule": per_rule,
        "micro": {"tier1": dict(zip(("precision", "recall", "f1"), _prf(tp, fp, fn))),
                  "tier1+2": dict(zip(("precision", "recall", "f1"), _prf(tp2, fp2, fn2)))},
        "subsets": subsets,
        "certification": {"clean_verdicts": clean_total, "sampled_for_review": m, "misses_found": misses,
                          "escape_rate_95ci": [round(lo, 5), round(hi, 5)],
                          "population_escape_rate": round(true_escape, 5),
                          "ci_covers_population_rate": lo <= true_escape <= hi,
                          "reviews_needed_to_prove_lt_0.1pct_at_95": zero_failure_sample_size(0.001)},
        "drift": {"bucket_violation_rate": [round(r, 4) for r in rates], "cusum_alarm_bucket": alarm},
    }
    with open(os.path.join(out_dir, "report.json"), "w") as fh:
        json.dump(report, fh, indent=2)
    return report
