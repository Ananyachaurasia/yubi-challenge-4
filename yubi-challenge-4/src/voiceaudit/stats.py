"""Statistics used to *certify* the audit, not just run it."""
from __future__ import annotations

import math


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - h) / d), min(1.0, (c + h) / d)


def zero_failure_sample_size(max_rate: float, confidence: float = 0.95) -> int:
    """Smallest n such that observing 0 misses in n reviews proves miss-rate < max_rate."""
    return math.ceil(math.log(1 - confidence) / math.log(1 - max_rate))


def percentile(sorted_vals: list, q: float):
    if not sorted_vals:
        return float("nan")
    k = min(len(sorted_vals) - 1, max(0, math.ceil(q * len(sorted_vals)) - 1))
    return sorted_vals[k]


def cusum(rates: list[float], target: float, slack: float, threshold: float) -> tuple[list[float], int]:
    """One-sided CUSUM for upward drift in violation rate. Returns (S_t series, first alarm index or -1)."""
    s, series, alarm = 0.0, [], -1
    for i, r in enumerate(rates):
        s = max(0.0, s + (r - target - slack))
        series.append(s)
        if alarm < 0 and s > threshold:
            alarm = i
    return series, alarm
