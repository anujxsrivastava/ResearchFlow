"""A second way of working out the figures behind the outlier and uneven-gap findings.

The finding code loops over cells in Python and takes quartiles from ``Series.quantile``. This module
uses numpy arrays and ``numpy.percentile`` (a different implementation of the same textbook rule),
``statistics.median`` and boolean masks. A finding is reported only when both ways agree."""

from __future__ import annotations

import statistics
from typing import Any

import numpy as np
import pandas as pd

from sie.datasets.models import Dataset


def _close(a: float, b: float) -> bool:
    return bool(np.isclose(a, b, rtol=1e-9, atol=1e-9))


def outliers_agree(ds: Dataset, column: str, k_fence: float, found: dict[str, float]) -> bool:
    """``found``: lo, hi, k (how many are outside), x (the most extreme), mean, median."""
    values = pd.to_numeric(ds.frame[column], errors="coerce").to_numpy(dtype=float)
    values = values[~np.isnan(values)]
    if len(values) == 0:
        return False
    q1, q3 = np.percentile(values, [25, 75])
    iqr = q3 - q1
    lo, hi = q1 - k_fence * iqr, q3 + k_fence * iqr
    far = values[(values < lo) | (values > hi)]
    if len(far) == 0:
        return False
    extreme = far[np.argmax(np.abs(far))]
    return (
        _close(lo, found["lo"])
        and _close(hi, found["hi"])
        and len(far) == int(found["k"])
        and _close(abs(extreme), abs(found["x"]))
        and _close(float(values.mean()), found["mean"])
        and _close(float(statistics.median(values.tolist())), found["median"])
    )


def gap_agrees(ds: Dataset, column: str, by: str, label: str, found: dict[str, Any]) -> bool:
    """``found``: rows in the group (n), empty in the group (m), rows (total), empty overall (miss)."""

    def empty(series: pd.Series) -> pd.Series:
        text = series.astype(object).map(lambda v: v.strip() if isinstance(v, str) else v)
        marked = text.isin(list(ds.options.na_values) + [""])
        return series.isna() | marked.fillna(False).astype(bool)

    mask = empty(ds.frame[column])
    group = ds.frame[by].astype(object).map(lambda v: None if pd.isna(v) else str(v))
    in_group = group == label
    return (
        len(mask) == found["total"]
        and int(mask.sum()) == found["miss"]
        and int(in_group.sum()) == found["n"]
        and int((mask & in_group).sum()) == found["m"]
    )
