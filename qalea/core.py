"""Experimental measurements only. No inferred quantum entropy guarantee."""

import math
import secrets
from itertools import groupby

SHOTS = 4096
BLOCK = 128
MARGIN = 128


def check(bits):
    if not isinstance(bits, str) or len(bits) != SHOTS or set(bits) - set("01"):
        raise ValueError("expected 4096 ordered binary shots")
    ones = bits.count("1")
    longest = max(sum(1 for _ in run) for _, run in groupby(bits))
    window = max(abs(bits[i : i + 256].count("1") - 128) for i in range(0, SHOTS, 256))
    lag = max(
        abs(sum(a == b for a, b in zip(bits, bits[i:])) / (SHOTS - i) - 0.5)
        for i in range(1, 17)
    )
    bias = abs(ones / SHOTS - 0.5)
    return dict(
        ones=ones,
        bias=bias,
        longest_run=longest,
        max_window_deviation=window,
        max_lag_deviation=lag,
        passed=bias <= 0.04 and longest < 32 and window <= 40 and lag <= 0.06,
    )


def toeplitz(bits, seed, m):
    """Row i is seed[i:i+n] reversed. Do not reuse a seed across batches."""
    n = len(bits)
    if not 0 < m <= n or len(seed) != n + m - 1 or set(bits + seed) - set("01"):
        raise ValueError("bad Toeplitz input")
    vector = int(bits, 2)
    return "".join(
        str((vector & int(seed[i : i + n][::-1], 2)).bit_count() % 2) for i in range(m)
    )


def extract(bits, k):
    if not check(bits)["passed"]:
        raise ValueError("health check failed")
    if type(k) is not int or not MARGIN + BLOCK <= k <= SHOTS:
        raise ValueError("invalid conditional entropy assumption")
    m = ((k - MARGIN) // BLOCK) * BLOCK
    seed = format(secrets.randbits(len(bits) + m - 1), f"0{len(bits) + m - 1}b")
    out = toeplitz(bits, seed, m)
    return seed, [
        format(int(out[i : i + BLOCK], 2), "032x") for i in range(0, m, BLOCK)
    ]


def features(report):
    return [
        report[k]
        for k in ("bias", "longest_run", "max_window_deviation", "max_lag_deviation")
    ]


def anomaly(history, current):
    if len(history) < 32:
        return None
    from sklearn.ensemble import IsolationForest

    model = IsolationForest(n_estimators=64, random_state=42, n_jobs=1).fit(
        [features(h) for h in history]
    )
    score = float(model.decision_function([features(current)])[0])
    if not math.isfinite(score):
        raise ValueError("invalid model score")
    return score
