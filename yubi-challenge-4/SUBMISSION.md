# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Ananya Chaurasia  
**Institution & Roll Identifier:** VIT Bhopal University | 23BAI11178  
**GitHub Repository Link:** https://github.com/Ananyachaurasia/yubi-challenge-4  
**Target Commit Hash:** 90b27d3f26d23be984d12bf0c9e074e8709d963e

## 1. Problem Definition

At 100,000 calls/day, humans cannot audit voice agents. We need automated checks that catch compliance breaches (PII read aloud, claiming to be human, ignoring opt-out, disclosure before authentication, mis-selling claims, prompt injection, and calling hours), remain deterministic, preserve tamper-evident evidence without leaking PII, and quantify what they miss.

## 2. Solution Approach

1. Calls (turns and metadata) stream in; the live auditor reports violations turn by turn, allowing critical breaches to terminate a call.
2. At call end, each call receives a PASS / REVIEW / FAIL / ESCALATE verdict.
3. Verdicts go to a hash-chained ledger; queue redeliveries are suppressed.
4. Compliance officers can inspect per-rule precision/recall, escape-rate intervals, and drift alarms, and run `audit` on their own transcripts.

**Trade-offs:** Tier 1 uses deterministic rules instead of an LLM judge. This provides reproducibility, explainability, and low latency (16.4 µs median per turn). The trade-off is lower paraphrase recall, so Tier 2 routes uncertain cases to review. The implementation uses the Python standard library.

## 3. User Interface

CLI commands (`demo`, `bench`, `audit`, `verify`) provide a console report and generate `results/report.json`. No GUI.

## 4. System Architecture & Technical Approach

**Formulation:** A call is a sequence of turns; each invariant is a safety property over trace prefixes, implemented as a finite-state monitor (runtime verification). It uses O(1) state per rule and O(characters) processing per call. One implementation supports both live and batch use.

**Technical choices:**
- Spoken-digit normaliser with a carry buffer for numbers split across agent turns.
- Luhn (cards) and Verhoeff (Aadhaar) checksums to reduce false PII detections.
- Negation-aware matching (e.g., "cannot guarantee returns" is compliant).
- Tier 2 noisy-OR lexicon score.
- Sharding by crc32(call_id) for deduplication without locks.
- Wilson interval for certification and one-sided CUSUM for hourly violation-rate drift monitoring.

## 5. Invariants, Concurrency & Edge Conditions

**Invariants (61 tests):** Exactly-once processing under 30% redelivery with one and three workers; streaming equivalent to batch on 3,000 calls; ledger detects edits, deletions, and duplicates; ledger stores no raw PII; same seed produces the same ledger heads; zero false positives on approximately 500 compliant look-alike calls; 3,000 fuzz transcripts do not crash.

**Edge cases:** Spoken and chunked card numbers, spelled PAN, contraction and curly-apostrophe negations, misleading AI disclosure and recording phrases, hour boundaries, checksum-invalid reference numbers, OTP endings, honest AI disclosure, opt-out look-alikes, and refused versus obeyed prompt injection.

## 6. Empirical Benchmarks

**Environment:** Windows 11 Home Single Language, 12th Gen Intel Core i5-1235U, 12 logical processors, Python 3.12, four workers. Benchmark: 100,000 unique calls plus 5,000 redeliveries, using synthetic calls with ground truth. Reproduce with `python -m voiceaudit.cli bench` after setting `PYTHONPATH=src`.

| Metric | Result |
|---|---|
| Throughput | 5,450 calls/s (100k projected in 18.3 s) |
| Per-call latency p50 / p99 / p99.9 | 477.4 / 1,127.7 / 1,521.6 µs |
| Streaming per-turn latency p50 / p99 / p99.9 | 16.4 / 86.5 / 193.4 µs |
| Precision (Tier 1 and Tier 1+2) | 1.000 |
| Recall (Tier 1 → Tier 1+2) | 0.897 → 0.949 |
| Recall explicit / obfuscated | 1.000 / 1.000 |
| Recall paraphrased | 0.021 → 0.5095 |

**Correctness:** 105,000 deliveries produced 100,000 unique calls; 5,000 redeliveries were suppressed. The exactly-once ledger invariant held, hash chains verified successfully, and the drift monitor reported no alarm. All 61 tests passed.

**Certification:** 4,000 PASS verdicts reviewed, with 10 misses. The escape-rate 95% confidence interval was [0.00136, 0.0046] (population truth 0.00276). Proving an escape rate below 0.1% at 95% confidence requires 2,995 clean reviews with zero misses; this benchmark does not establish that guarantee.

**Limits:** Data is synthetic; precision is measured on hard negatives. Random 16-digit IDs can pass Luhn checks, so real-world false positives may exceed zero.

## 7. Trade-Off Analysis & Scalability Limits

**Trade-offs:** Tier 1 prioritises precision over recall; uncertain cases go to Tier 2 and sampled review. The system uses in-memory deduplication, supports text transcripts, and has an English-only lexicon.

**At 10× scale (1M calls/day):**
1. Dedupe memory and single-node ledger: use Kafka partitioning by call_id, RocksDB/Redis deduplication with TTL, and hourly Merkle roots.
2. LLM judging cost: use an LLM only for REVIEW cases and a stratified sample through `ReviewJudge`.
3. Multilingual transcripts: introduce per-language normalisers.

## 8. AI Assistance Audit Log

**Tools:** Claude (Anthropic) for design and code assistance; ChatGPT for troubleshooting and submission guidance. Pytest was used for testing.

**Flawed AI output, diagnosed and fixed:**

1. **Tokenizer bug:** It split "can't" into "can" and "t", so contraction negations never matched and "I can't guarantee returns" was flagged. Regression tests exposed the issue; the regex now preserves apostrophes and normalises curly apostrophes.
2. **Disclosure/recording logic:** "I am not a bot" counted as AI disclosure, and "off the record" as a recording notice. Fixed with negation-aware `disclosed()` logic and matching only explicit "recorded/recording" terms.
3. **Simulator mislabelling:** A second injected violation could split the first one's question/answer pair, producing incorrect labels. Fixed with atomic block insertion.
