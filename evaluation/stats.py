"""Statistics for the evaluation.

Repeats of one scenario are not independent, so the unit of resampling is the
scenario: repeats are averaged first, then whole scenarios are resampled.
Configurations are compared on the same scenarios (paired), and p-values are
corrected with Holm's method.
"""

from __future__ import annotations

from collections import defaultdict
from itertools import product

import numpy as np
from scipy.stats import beta

DRAWS = 10_000


def by_scenario(rows: list[dict], numerator: str, denominator: str | None = None) -> np.ndarray:
    """One row per scenario: [sum of numerator, sum of denominator (or count)]."""
    groups: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for row in rows:
        groups[row["scenario"]][0] += float(row[numerator])
        groups[row["scenario"]][1] += float(row[denominator]) if denominator else 1.0
    return np.array([groups[k] for k in sorted(groups)])


def rate(table: np.ndarray) -> float | None:
    total = table[:, 1].sum()
    return float(table[:, 0].sum() / total) if total else None


def bootstrap_ci(table: np.ndarray, seed: int = 1) -> list[float] | None:
    if not table[:, 1].sum():
        return None
    rng = np.random.default_rng(seed)
    picks = rng.integers(len(table), size=(DRAWS, len(table)))
    sums = table[picks].sum(axis=1)
    sums = sums[sums[:, 1] > 0]
    return [float(x) for x in np.percentile(sums[:, 0] / sums[:, 1], [2.5, 97.5])]


def measure(rows: list[dict], numerator: str, denominator: str | None = None) -> dict:
    table = by_scenario(rows, numerator, denominator) if rows else np.zeros((0, 2))
    if not len(table) or rate(table) is None:
        return {"value": None, "ci": None}
    return {"value": round(rate(table), 4), "ci": [round(x, 4) for x in bootstrap_ci(table)]}


def zero_success_upper_bound(scenarios: int, confidence: float = 0.95) -> float:
    """Largest true rate still consistent with no success in n independent scenarios."""
    return float(beta.ppf(confidence, 1, scenarios))


def paired_difference(a: list[dict], b: list[dict], key: str) -> dict:
    """Mean of (a - b) over shared scenarios, with a sign-flip permutation p-value."""
    left, right = by_scenario(a, key), by_scenario(b, key)
    diff = left[:, 0] / left[:, 1] - right[:, 0] / right[:, 1]
    rng = np.random.default_rng(2)
    boot = diff[rng.integers(len(diff), size=(DRAWS, len(diff)))].mean(axis=1)
    moved = diff[diff != 0]
    if len(moved) == 0:
        p = 1.0
    elif len(moved) <= 14:  # small enough to try every combination of signs
        signs = np.array(list(product((-1, 1), repeat=len(moved))))
        p = float(np.mean(np.abs(signs @ moved) >= abs(moved.sum()) - 1e-12))
    else:
        signs = rng.choice((-1, 1), size=(100_000, len(moved)))
        p = float((np.sum(np.abs(signs @ moved) >= abs(moved.sum()) - 1e-12) + 1) / 100_001)
    return {
        "difference": round(float(diff.mean()), 4),
        "ci": [round(float(x), 4) for x in np.percentile(boot, [2.5, 97.5])],
        "p": p,
    }


def holm(p_values: list[float]) -> list[float]:
    order = np.argsort(p_values)
    adjusted, running = [0.0] * len(p_values), 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, p_values[index] * (len(p_values) - rank)))
        adjusted[index] = running
    return adjusted
