"""Summary statistics for evaluation runs."""

from collections.abc import Sequence
from math import ceil, floor


def percentile(values: Sequence[float], q: float) -> float:
    """Interpolate quantile q in [0, 1]. Empty samples report zero."""
    if not 0 <= q <= 1:
        raise ValueError("q must be between 0 and 1")
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low, high = floor(position), ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def percent_change(before: float, after: float) -> float:
    """Use zero for undefined percentages. Gates handle increases from zero separately."""
    return (after - before) / before * 100 if before else 0.0
