"""Thống kê nhỏ, không phụ thuộc thư viện ngoài."""
from __future__ import annotations

import math


def percentile(values: list[float], p: float) -> float | None:
    data = sorted(v for v in values if v is not None)
    if not data:
        return None
    k = (len(data) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return data[lo] if lo == hi else data[lo] + (data[hi] - data[lo]) * (k - lo)


def mean(values: list[float]) -> float | None:
    data = [v for v in values if v is not None]
    return sum(data) / len(data) if data else None


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Khoảng tin cậy 95% Wilson cho một tỷ lệ; hợp với mẫu nhỏ và tỷ lệ gần 0 hoặc 1."""
    if n == 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def cohen_kappa(a: list[str], b: list[str]) -> float | None:
    """Mức đồng thuận giữa giám khảo mô hình và người gán nhãn, đã trừ phần trùng ngẫu nhiên."""
    pairs = [(x, y) for x, y in zip(a, b) if x and y]
    if not pairs:
        return None
    labels = sorted({x for x, _ in pairs} | {y for _, y in pairs})
    n = len(pairs)
    observed = sum(1 for x, y in pairs if x == y) / n
    expected = sum((sum(1 for x, _ in pairs if x == l) / n) * (sum(1 for _, y in pairs if y == l) / n) for l in labels)
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)
