# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** [FULL NAME]
**Institution & Roll Identifier:** [COLLEGE NAME | ROLL NUMBER]
**GitHub Repository Link:** [REPO URL]
**Target Commit Hash:** [SHA, 7–40 chars]

## 1. Problem Definition
At 100,000 calls/day, humans cannot audit voice agents. We need automated checks that (a) catch breaches (PII read aloud, claiming to be human, ignoring opt-out, disclosure before authentication, mis-selling claims, prompt injection, calling hours), (b) are deterministic, (c) leave tamper-evident evidence without leaking PII, and (d) quantify what they miss.

## 2. Solution Approach
1. Calls (turns + metadata) stream in; the live auditor reports violations turn by turn, so a critical breach can terminate the call.
2. At call end each call gets PASS / REVIEW / FAIL / ESCALATE.
3. Verdicts go to a hash-chained ledger; queue redeliveries are suppressed.
4. The compliance officer reads per-rule precision/recall, an escape-rate interval and a drift alarm, and can run `audit` on own transcripts.

**Trade-offs.** Tier 1 uses deterministic rules, not an LLM judge: reproducible, ~12 µs/turn, explainable, free per call; the price is paraphrase recall, so Tier 2 (phrase scorer) only routes to review. Standard library only.

## 3. User Interface
CLI (`demo`, `bench`, `audit`, `verify`) with a console report and `results/report.json`. No GUI.

## 4. System Architecture & Technical Approach
**Formulation.** A call is a sequence of turns; each invariant is a safety property over trace prefixes, implemented as a finite-state monitor (runtime verification): O(1) state per rule, O(characters) per call. One implementation serves live and batch use.

**Choices.**
- Spoken-digit normaliser plus a carry buffer for numbers split across agent turns: leaks arrive as "four one one one…".
- Luhn (cards) and Verhoeff (Aadhaar) checksums, so ordinary long IDs don't fire the PII rule.
- Negation-aware matching ("cannot guarantee returns" is compliant).
- Tier 2: noisy-OR lexicon score 1−Π(1−wᵢ).
- Sharding by crc32(call_id): per-shard dedupe equals global dedupe, no locks.
- Certification: Wilson interval on a reviewed sample of PASS verdicts; zero-failure size n=ln(1−c)/ln(1−p); one-sided CUSUM on hourly violation rate.

## 5. Invariants, Concurrency & Edge Conditions
**Invariants (61 tests):** exactly-once under 30% redelivery (1 and 3 workers); streaming ≡ batch on 3,000 calls; ledger detects edit, deletion, duplicate; ledger holds no raw PII; same seed ⇒ same ledger heads; zero false positives on ~500 compliant look-alike calls; 3,000 fuzz transcripts don't crash.

**Edge cases:** spoken and chunked card numbers (customer "uh-huh" between chunks), spelled PAN, "can't"/curly-apostrophe negations, "I am not a bot", "off the record", hour boundaries 9.0 / 20.99 / 21.0, Luhn-failing reference numbers, "OTP … ending 4821", honest "I'm an AI", opt-out look-alikes, injection refused vs obeyed.

## 6. Empirical Benchmarks
**Environment:** 1 vCPU, Python 3.12.3, 100,000 unique calls (+5% redeliveries), 6% violation rate, seed 1337, synthetic calls with ground truth. Reproduce: `make bench`.

| Metric | Result |
|---|---|
| Throughput | 4,247 calls/s, one core (100k in 23.5 s) |
| Per-call latency p50 / p99 | 176 / 274 µs |
| Streaming per-turn p50 / p99 / p99.9 | 12 / 45 / 60 µs |
| Precision (Tier 1 and 1+2) | 1.000 |
| Recall (Tier 1 → 1+2) | 0.897 → 0.949 |
| Recall explicit / obfuscated | 1.000 / 1.000 |
| Recall paraphrased | 0.02 → 0.51 |

**Certification:** 1,000 PASS verdicts reviewed, 1 miss, escape rate 95% CI [0.02%, 0.56%] (population truth 0.28%). Proving "<0.1%" needs 2,995 clean reviews with zero misses, so I do not claim it.

**Limits:** data is synthetic; precision is measured only on my hard negatives. Random 16-digit IDs pass Luhn ~10% (≈4% after prefix filter), so real false positives will exceed 0.

## 7. Trade-Off Analysis & Scalability Limits
**Trade-offs:** precision over recall in Tier 1 (gap goes to Tier 2 and sampled review); in-memory dedupe; text only; English-only lexicon.

**At 10× (1M calls/day):** CPU is not the limit (~4 min single-core). Bottlenecks and fixes:
1. Dedupe memory, single-node ledger → Kafka partitioned by call_id, RocksDB/Redis dedupe with TTL, hourly Merkle roots.
2. LLM judging cost → LLM only on REVIEW (~0.3% of calls) plus a stratified sample, via `ReviewJudge`.
3. Multilingual transcripts → per-language normalisers.

## 8. AI Assistance Audit Log
**Tools:** Claude (Anthropic) in claude.ai for design and code; pytest.

**Flawed AI output, diagnosed and fixed:**
1. *Tokenizer bug.* It split "can't" into "can" + "t", so contraction negations never matched and "I can't guarantee returns" was flagged. Found by regression tests; regex now keeps apostrophes, normalises ’.
2. *Disclosure/recording logic.* "I am not a bot" counted as AI disclosure; "off the record" as a recording notice. Found by inspecting false negatives; added negation-aware `disclosed()`, matched only "recorded/recording".
3. *Simulator mislabelling.* A second injected violation could split the first one's question/answer pair, giving wrong labels. Fixed with atomic block insertion.
