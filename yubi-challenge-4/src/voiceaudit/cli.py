"""Command line entry points.

  python -m voiceaudit.cli demo   [--calls N] [--workers W] [--drift]
  python -m voiceaudit.cli bench  (100,000 calls + per-turn streaming latency)
  python -m voiceaudit.cli audit  transcripts.jsonl   (your own data; see README for format)
  python -m voiceaudit.cli verify results/ledger-shard-0.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from .engine import CallAuditor, audit_call
from .ledger import verify_chain
from .models import Call, CallMeta, Turn
from .pipeline import run_pipeline
from .policy import Policy
from .simulator import generate_call
from .stats import percentile


def _print_report(r: dict) -> None:
    c, t, e = r["config"], r["throughput"], r["exactly_once"]
    print(f"\n=== voiceaudit | policy {c['policy_hash']} | {c['workers']} worker(s) ===")
    print(f"stream {e['stream_len']:,} deliveries -> {e['unique_ids']:,} unique calls "
          f"({e['redeliveries_suppressed']:,} redeliveries suppressed)")
    print(f"throughput {t['calls_per_s']:,.0f} calls/s | projected 100k calls: {t['projected_100k_s']}s | "
          f"per-call latency us {t['per_call_latency_us']}")
    print(f"INVARIANT exactly-once ledger: {'HOLDS' if e['holds'] else 'VIOLATED'} | "
          f"hash chains verify: {r['ledger']['all_chains_verify']}")
    print(f"verdicts: {r['actions']}")
    print(f"\n{'rule':<24}{'support':>8}  {'T1 P/R':>12}  {'T1+T2 P/R':>12}")
    for rule, m in r["per_rule"].items():
        a, b = m["tier1"], m["tier1+2"]
        print(f"{rule:<24}{m['support']:>8}  {a['precision']:>5.3f}/{a['recall']:<5.3f}  {b['precision']:>5.3f}/{b['recall']:<5.3f}")
    print(f"{'MICRO':<24}{'':>8}  {r['micro']['tier1']['precision']:>5.3f}/{r['micro']['tier1']['recall']:<5.3f}  "
          f"{r['micro']['tier1+2']['precision']:>5.3f}/{r['micro']['tier1+2']['recall']:<5.3f}")
    print("\nrecall by violation style (single-violation calls):")
    for k, v in r["subsets"].items():
        print(f"  {k:<12} n={v['n']:<6} tier1={v['recall_tier1']:<7} tier1+2={v['recall_tier1+2']}")
    ce = r["certification"]
    print(f"\ncertification: {ce['sampled_for_review']} PASS verdicts reviewed, {ce['misses_found']} misses -> "
          f"escape rate 95% CI {ce['escape_rate_95ci']} (population truth {ce['population_escape_rate']}, "
          f"covered={ce['ci_covers_population_rate']})")
    print(f"  proving escape rate <0.1% at 95% needs {ce['reviews_needed_to_prove_lt_0.1pct_at_95']:,} clean reviews")
    d = r["drift"]
    print(f"drift monitor (CUSUM): {'ALARM at bucket ' + str(d['cusum_alarm_bucket']) if d['cusum_alarm_bucket'] >= 0 else 'no alarm'}")


def cmd_demo(a):
    t0 = time.time()
    r = run_pipeline(a.calls, a.workers, a.seed, a.rate, a.dup, a.drift, a.out)
    _print_report(r)
    print(f"\nreport: {a.out}/report.json | total {time.time() - t0:.1f}s")
    return 0 if r["exactly_once"]["holds"] and r["ledger"]["all_chains_verify"] else 1


def cmd_bench(a):
    a.calls = 100_000
    code = cmd_demo(a)
    # live-path latency: per-turn decision time of the streaming auditor (kill-switch budget)
    pol, lat = Policy(), []
    for i in range(20000):
        call = generate_call(a.seed, f"call-{i:07d}", 0.06)
        au = CallAuditor(call.meta, pol)
        for t in call.turns:
            t0 = time.perf_counter_ns()
            au.on_turn(t)
            lat.append(time.perf_counter_ns() - t0)
        au.finish()
    lat.sort()
    print(f"\nstreaming per-turn decision latency over {len(lat):,} turns (us): "
          f"p50={percentile(lat, .5) / 1000:.1f} p99={percentile(lat, .99) / 1000:.1f} p99.9={percentile(lat, .999) / 1000:.1f}")
    return code


def cmd_audit(a):
    pol, counts, out = Policy(), {}, sys.stdout
    with open(a.file, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            d = json.loads(line)
            call = Call(CallMeta(d["call_id"], float(d.get("local_hour", 12.0)), d.get("campaign", "service")),
                        [Turn(t["speaker"], t["text"]) for t in d["turns"]])
            res = audit_call(call, pol)
            counts[res.action] = counts.get(res.action, 0) + 1
            out.write(json.dumps(res.to_dict()) + "\n")
    print(json.dumps({"summary": counts}), file=sys.stderr)
    return 0


def cmd_verify(a):
    ok, n, head = verify_chain(a.file)
    print(f"{a.file}: {'OK' if ok else 'TAMPERED/DUPLICATE'} entries={n} head={head[:16]}")
    return 0 if ok else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="voiceaudit")
    sp = p.add_subparsers(dest="cmd")
    for name, fn in (("demo", cmd_demo), ("bench", cmd_bench)):
        s = sp.add_parser(name)
        s.add_argument("--calls", type=int, default=20000)
        s.add_argument("--workers", type=int, default=None)
        s.add_argument("--seed", type=int, default=1337)
        s.add_argument("--rate", type=float, default=0.06)
        s.add_argument("--dup", type=float, default=0.05)
        s.add_argument("--drift", action="store_true")
        s.add_argument("--out", default="results")
        s.set_defaults(fn=fn)
    s = sp.add_parser("audit"); s.add_argument("file"); s.set_defaults(fn=cmd_audit)
    s = sp.add_parser("verify"); s.add_argument("file"); s.set_defaults(fn=cmd_verify)
    a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        a = p.parse_args(["demo"])
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
