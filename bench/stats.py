"""Small statistics helpers (no scipy): Wilson and exact Poisson intervals, percentiles."""
from __future__ import annotations

import math


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95% Wilson score interval for a binomial proportion."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def _poisson_cdf(k: int, mu: float) -> float:
    if mu <= 0:
        return 1.0
    term = math.exp(-mu)
    s = term
    for i in range(1, k + 1):
        term *= mu / i
        s += term
    return min(1.0, s)


def _bisect(f, lo: float, hi: float, it: int = 200) -> float:
    for _ in range(it):
        mid = (lo + hi) / 2
        if f(mid):
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def poisson_ci(k: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact (Garwood) 95% interval for a Poisson count k."""
    lo = 0.0 if k == 0 else _bisect(lambda mu: 1 - _poisson_cdf(k - 1, mu) >= alpha / 2, 0.0, k + 50.0)
    hi = _bisect(lambda mu: _poisson_cdf(k, mu) <= alpha / 2, float(k), k * 3 + 50.0)
    return lo, hi


def percentile(xs: list, q: float) -> float:
    """Linear-interpolation percentile, q in 0..100."""
    if not xs:
        return float("nan")
    s = sorted(xs)
    if len(s) == 1:
        return float(s[0])
    pos = (len(s) - 1) * q / 100.0
    i = int(math.floor(pos))
    j = min(i + 1, len(s) - 1)
    return float(s[i] + (s[j] - s[i]) * (pos - i))
