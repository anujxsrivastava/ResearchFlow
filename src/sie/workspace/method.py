"""The plain-words recipe behind one result: what was calculated, on which rows, how it was checked.

Built only from the result's own spec and check status, so it can never describe something other than what
was run. A result card shows it under "How this was calculated"."""

from __future__ import annotations

from typing import Any

_FUNCTIONS = {
    "mean": "average",
    "sum": "total",
    "median": "middle value (median)",
    "min": "smallest value",
    "max": "largest value",
    "count": "number of filled values",
    "std": "spread (standard deviation)",
}


def _metric(label: str) -> str:
    column, _, fn = label.rpartition(":")
    return f"the {_FUNCTIONS.get(fn, fn)} of {column}"


def _names(value: Any) -> str:
    items = value if isinstance(value, list) else [value]
    return " and ".join(str(v) for v in items)


def method_lines(spec: dict[str, Any], status: str, reason: str = "") -> list[str]:
    """Short sentences, most important first. ``spec`` is the operation spec as data."""
    op = spec.get("op")
    lines: list[str] = []
    if op == "group_aggregate":
        metrics = ", ".join(_metric(m) for m in spec.get("metrics", []))
        lines.append(
            f"Rows are put in groups by {_names(spec.get('by'))}; for each group I calculate {metrics}."
        )
        lines.append("Groups are listed largest first.")
    elif op == "top_n":
        m = _metric(spec.get("metric", ""))
        lines.append(
            f"Rows are grouped by {_names(spec.get('by'))}; for each group I calculate {m}. "
            f"The {spec.get('n')} groups with the {'largest' if spec.get('order') == 'desc' else 'smallest'} "
            "value are shown."
        )
    elif op == "time_trend":
        lines.append(
            f"Rows are put into {spec.get('freq', 'month')}s using {spec.get('date_column') or spec.get('date')}; "
            f"for each {spec.get('freq', 'month')} I calculate {_metric(spec.get('metric', ''))}."
        )
    elif op == "value_counts":
        lines.append(
            f"I count the rows for each value of {spec.get('column')} and show the {spec.get('top')} most "
            "common, with each one's share of all rows."
        )
    elif op == "correlation":
        lines.append(
            f"For every pair of the number columns ({_names(spec.get('columns'))}) I calculate the "
            f"{spec.get('method', 'pearson')} correlation, using only rows where both have a value."
        )
        lines.append(
            "A correlation shows two columns move together; it does not show one causes the other."
        )
    elif op == "describe":
        lines.append(
            "For each column I calculate count, missing, distinct values and the usual summary numbers."
        )
    else:
        lines.append("A fixed recipe run on a copy of your data.")
    lines.append(
        "Empty cells are left out of each calculation, never counted as zero. Your loaded data is unchanged."
    )
    if status == "verified":
        lines.append(
            "Checked: a second, separate program recalculated this from the raw rows and both agree, so it can "
            "be exported."
        )
    else:
        lines.append(f"Not checked: {reason or status}. It is not exported.")
    return lines
