"""Choose the starter analyses from a profile. Fixed rules, so the same profile gives the same plan.

The plan holds ``OperationSpec`` objects only; every number is computed later by ``sie.datasets``.
Rules (documented in docs/CSV_JOURNEY_DESIGN.md):
* describe: always, as the first analysis.
* numeric column: integer or decimal, not constant, and not identifier-like (an integer column whose
  values are all distinct, or 90% distinct with an id-like name such as id, index, key, code; or a
  profile hint saying so).
* category column: text with 2 to 50 distinct values and at most half as many distinct values as rows.
  Boolean columns are not planned automatically.
* date column: type date or datetime.
At most ``MAX_ANALYSES`` analyses; at most 2 category columns and 2 numeric columns are used. The numeric
columns are ordered money-like names first (revenue, amount, price...), counts last. The correlation
analysis uses the 6 columns in the strongest correlations when there are more than 6 numeric columns.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from sie.datasets.models import (
    Correlation,
    Dataset,
    Describe,
    ProfileResult,
    TimeTrend,
    TopN,
    ValueCounts,
)
from sie.workspace.models import PlannedAnalysis

MAX_ANALYSES = 8
MAX_CATEGORIES = 2
MAX_NUMERIC = 2
MAX_CORRELATION_COLUMNS = 6
TOP_N = 10
CATEGORY_MAX_DISTINCT = 50


_ID_WORDS = {"id", "index", "key", "no", "number", "code", "uuid", "idx"}


MANY_IDS = 20  # an id-named whole-number column with more values than this is an identifier


def _id_name(name: str) -> bool:
    words = "".join(ch if ch.isalnum() else " " for ch in name.lower()).split()
    return bool(set(words) & _ID_WORDS) or name.lower().endswith("id")


def _is_counter(c: Any) -> bool:
    """Whole numbers that run without a gap (1, 2, 3 ... n): a row counter, not a measurement."""
    try:
        return int(float(c.max)) - int(float(c.min)) + 1 == c.non_null
    except (TypeError, ValueError):
        return False


def _unique_measure(c: Any) -> bool:
    """A whole-number column whose every value differs is usually an identifier, but not when its name
    says it is money or a count (revenue, salary, price, quantity...) and neither the name nor a gap-free
    run of numbers says it labels rows. A heuristic on the name only."""
    return _name_rank(c.name) != 1 and not _id_name(c.name) and not _is_counter(c)


def _numeric(profile: ProfileResult) -> list[str]:
    out = []
    for c in profile.column_profiles:
        if c.type not in ("integer", "decimal") or c.name in profile.constant_columns:
            continue
        identifier_like = (
            (
                c.type == "integer"
                and c.non_null >= 3
                and c.distinct == c.non_null
                and not _unique_measure(c)
            )
            or (
                c.type == "integer"
                and _id_name(c.name)
                and (c.distinct >= 0.9 * c.non_null or c.distinct > MANY_IDS)
            )
            or any("identifier" in h.lower() for h in c.hints)
        )
        if not identifier_like:
            out.append(c.name)
    return out


_MONEY = (
    "revenue", "amount", "sales", "sale", "price", "total", "cost", "profit", "income", "salary",
    "spend", "turnover", "fee", "payment", "balance", "value", "margin", "budget", "wage",
    "fare", "charge", "earning",
)  # fmt: skip
_QUANTITY = ("qty", "quantity", "units", "count", "num", "items", "pieces")
CORRELATION_SCAN_ROWS = 20_000


def _name_rank(name: str) -> float:
    """Under 1 for a name that sounds like money, 1 for anything else, 2 for a count of things: the quantity
    a person usually wants first is the money one. Among money names the earlier word of ``_MONEY`` wins
    (revenue and amount before price), so a total is not pushed behind a unit price by column order alone.
    A heuristic on the name only; ties keep column order."""
    low = name.lower()
    hits = [i for i, w in enumerate(_MONEY) if w in low]
    if hits:
        return min(hits) / 100
    if any(w in low for w in _QUANTITY):
        return 2
    return 1


_AVERAGED = ("price", "rate", "ratio", "margin", "percent", "pct", "age", "score", "rating",
             "temperature", "discount")  # fmt: skip
_TOTALS = ("total", "sum", "revenue", "amount", "sales", "cost", "profit", "spend", "income")


def summary_function(name: str) -> str:
    """``mean`` for a column that is a level or a rate (a unit price, an age, a margin): adding those up
    says nothing. ``sum`` for the rest. A heuristic on the name only; asking for either stays possible."""
    low = name.lower()
    if any(w in low for w in _TOTALS):
        return "sum"
    return "mean" if any(w in low for w in _AVERAGED) else "sum"


def ranked_numeric(profile: ProfileResult) -> list[str]:
    names = _numeric(profile)
    return sorted(names, key=lambda n: (_name_rank(n), names.index(n)))


def _strongest_columns(ds: Dataset, names: list[str], limit: int) -> list[str]:
    """The columns that take part in the strongest correlations, found on up to 20,000 rows. Only
    chooses which columns are shown; the figures themselves come from the checked Correlation analysis."""
    import pandas as pd

    frame = ds.frame.head(CORRELATION_SCAN_ROWS)
    cols = {n: pd.to_numeric(frame[n], errors="coerce") for n in names if n in frame.columns}
    cols = {n: v for n, v in cols.items() if v.nunique() > 1}
    if len(cols) <= limit:
        return [n for n in names if n in cols]
    matrix = pd.DataFrame(cols).corr()
    pairs = []
    order = list(cols)
    for i, a in enumerate(order):
        for b in order[i + 1 :]:
            r = matrix.loc[a, b]
            if not math.isnan(r):
                pairs.append((-abs(float(r)), a, b))
    chosen: list[str] = []
    for _, a, b in sorted(pairs):
        for n in (a, b):
            if n not in chosen and len(chosen) < limit:
                chosen.append(n)
        if len(chosen) >= limit:
            break
    return [n for n in names if n in chosen]


def _categories(profile: ProfileResult) -> list[str]:
    return [
        c.name
        for c in profile.column_profiles
        if c.type == "text"
        and 2 <= c.distinct <= CATEGORY_MAX_DISTINCT
        and c.distinct * 2 <= c.non_null
    ]


def _dates(profile: ProfileResult) -> list[str]:
    return [c.name for c in profile.column_profiles if c.type in ("date", "datetime")]


def choose_frequency(low: str | None, high: str | None) -> str:
    """Calendar frequency from the span of the date column: up to 62 days -> day, up to about 3 years ->
    month, up to 10 years -> quarter, else year. Unreadable bounds give month."""
    try:
        span = (date.fromisoformat(str(high)[:10]) - date.fromisoformat(str(low)[:10])).days
    except (TypeError, ValueError):
        return "month"
    if span <= 62:
        return "day"
    if span <= 1100:
        return "month"
    if span <= 3650:
        return "quarter"
    return "year"


def plan_analyses(profile: ProfileResult, ds: Dataset | None = None) -> list[PlannedAnalysis]:
    if profile.rows == 0 or profile.columns == 0:
        return []
    by_name = {c.name: c for c in profile.column_profiles}
    numeric = ranked_numeric(profile)[:MAX_NUMERIC]
    categories = _categories(profile)[:MAX_CATEGORIES]
    dates = _dates(profile)
    plan: list[PlannedAnalysis] = [
        PlannedAnalysis("describe", "Column summary", Describe(), "table")
    ]

    def add(title: str, spec: object, chart: str, x: str | None, y: str | None) -> None:
        if len(plan) < MAX_ANALYSES:
            plan.append(PlannedAnalysis(f"a{len(plan)}", title, spec, chart, x, y))  # type: ignore[arg-type]

    for cat in categories:
        add(
            f"Number of rows by {cat}",
            ValueCounts(column=cat, top=15, normalize=True),
            "bar",
            "value",
            "count",
        )
    if numeric:
        for cat in categories:
            fn = summary_function(numeric[0])
            metric = f"{numeric[0]}:{fn}"
            word = "Sum" if fn == "sum" else "Average"
            groups = by_name[cat].distinct
            title = (
                f"{word} of {numeric[0]} by {cat}"  # every group fits: "Top N" would be misleading
                if groups <= TOP_N
                else f"Top {TOP_N} {cat} by {word.lower()} of {numeric[0]}"
            )
            add(
                title,
                TopN(by=cat, metric=metric, n=TOP_N, used_counts=True),
                "bar",
                cat,
                metric,
            )
    if dates:
        when = by_name[dates[0]]
        freq = choose_frequency(when.min, when.max)
        fn = summary_function(numeric[0]) if numeric else "sum"
        metric = f"{numeric[0]}:{fn}" if numeric else "rows"
        what = (
            f"{'sum' if fn == 'sum' else 'average'} of {numeric[0]}"
            if numeric
            else "number of rows"
        )
        add(
            f"{what.capitalize()} by {freq} ({dates[0]})",
            TimeTrend(date_column=dates[0], metric=metric, freq=freq),  # type: ignore[arg-type]
            "line",
            "period",
            metric,
        )
    everything = _numeric(profile)
    if ds is not None and len(everything) > MAX_CORRELATION_COLUMNS:
        corr_cols = _strongest_columns(ds, everything, MAX_CORRELATION_COLUMNS)
    else:
        corr_cols = everything[:MAX_CORRELATION_COLUMNS]
    if len(corr_cols) >= 2:
        add(
            "Correlation between numeric columns",
            Correlation(columns=corr_cols),
            "heatmap",
            None,
            None,
        )
    return plan
