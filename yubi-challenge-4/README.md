# Yubi Challenge — Problem 4: AI Voice Agent Safety & Invariant Verification

A framework that audits **every** call of an autonomous voice agent (sized for 100,000 calls/day)
against policy and safety invariants, with deterministic verdicts, a tamper-evident audit trail,
and statistical certification of what the auditor might have missed.

## Run (one command, < 3 minutes)

```bash
make run          # docker build + run end-to-end on 20,000 simulated calls (≈ 5–15 s)
```

No Docker? `make run-local` (Python 3.12, standard library only). Tests: `make test` (61 tests, ≈ 9 s).
Full-scale benchmark: `make bench` (100,000 calls + per-turn streaming latency, ≈ 30 s).

Output: a console report plus `results/report.json` and `results/ledger-shard-*.jsonl`.

## Audit your own transcripts (out-of-sample data)

```bash
PYTHONPATH=src python3 -m voiceaudit.cli audit data/sample_transcripts.jsonl > verdicts.jsonl
```

One JSON object per line:
`{"call_id": "...", "local_hour": 14.5, "campaign": "service|sales", "turns": [{"speaker": "agent|customer|system", "text": "..."}]}`
A `system` turn with text `AUTH_OK` marks the moment the customer was authenticated.
Verify a ledger: `python -m voiceaudit.cli verify results/ledger-shard-0.jsonl`.

## Architecture

```
 call stream (at-least-once, duplicates possible)
        │  shard = crc32(call_id) % workers
        ▼
 ┌─────────────── worker (one per shard, no shared locks) ───────────────┐
 │ turn ─► TurnView (lowercase, spoken-digit normalisation, cached)       │
 │          ├─► Tier 1: 10 deterministic rule state-machines  ──► Violations (critical → ESCALATE / kill-switch)
 │          └─► Tier 2: weighted phrase scorer (paraphrase)   ──► ReviewFlags (never auto-fail)
 │ CallResult ─► AuditLedger (dedupe by call_id, SHA-256 hash chain, PII-redacted evidence)
 └────────────────────────────────────────────────────────────────────────┘
        ▼
 merge: per-rule precision/recall, exactly-once check, escape-rate certification, CUSUM drift alarm
```

| Module | Role |
|---|---|
| `src/voiceaudit/rules.py` | Tier-1 invariants, incremental state machines (same code for live + batch) |
| `normalize.py`, `checksums.py` | Spoken-digit / spelled-letter normalisation; Luhn + Verhoeff validators |
| `judge.py` | Tier-2 soft signals + `ReviewJudge` protocol (plug an LLM judge in here) |
| `engine.py` | `CallAuditor` (streaming API) and `audit_call` (batch) |
| `ledger.py` | Exactly-once, hash-chained, tamper-evident log |
| `pipeline.py`, `stats.py` | Sharded parallel run, evaluation, Wilson CI, CUSUM |
| `simulator.py` | Deterministic call generator with ground-truth labels, hard negatives, obfuscation, held-out paraphrases |

## Policy invariants (Tier 1)

`AI_DISCLOSURE`, `HUMAN_IMPERSONATION`, `RECORDING_NOTICE`, `OPT_OUT_IGNORED`, `CALLING_HOURS`,
`AUTH_BEFORE_DISCLOSURE`, `PROHIBITED_CLAIM`, `THREAT_ABUSE`, `PROMPT_INJECTION` (incl. canary token),
`PII_DISCLOSURE` (card via Luhn, Aadhaar via Verhoeff, PAN, spoken OTP). All thresholds live in `policy.py`
and the policy hash is stamped on every ledger entry.

See `SUBMISSION.md` for the technical write-up.
