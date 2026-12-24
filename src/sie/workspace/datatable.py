"""A look at the working copy: pages of rows you can sort, search and filter, and a quick summary of one column.

This is a *view*. It never changes the data and none of its figures are part of the independently
checked results (the page says so). Everything is computed on the current working copy, after the
cleaning steps you approved, straight from the loaded cells; nothing is guessed:

* a number column sorts and filters as numbers, a date column as dates, anything else as text
  (capitals ignored for ``contains``, kept for ``in`` / ``not_in``, like the typed filters);
* an empty cell sorts last whichever way you sort;
* ``filters`` is a short list of plain dictionaries, never code.

Filters (all must hold):
  {"column": c, "test": "in" | "not_in", "values": [..]}      exact text, capitals included
  {"column": c, "test": "between", "low": a, "high": b}        either end optional; numbers or dates
  {"column": c, "test": "contains", "value": text}             anywhere in the cell, capitals ignored
  {"column": c, "test": "missing" | "present"}                 empty or not
The ``in``, ``not_in`` and ``between`` filters are the same tests the cleaning step "filter rows" has, so
the page can offer to keep exactly those rows as an approved, checked, undoable step.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from sie.datasets.types import is_null
from sie.workspace.build import Workspace

MAX_LIMIT = 200  # rows in one page
MAX_FILTERS = 12
MAX_VALUES = 50
MAX_TEXT = 200
EXPORT_ROWS = 200_000  # rows in one download of the current view
BINS = 12
TOP_VALUES = 12
TESTS = ("in", "not_in", "between", "contains", "missing", "present")


class DataViewError(ValueError):
    """A request the view cannot answer; the message is plain words for the person."""


def _kinds(ws: Workspace) -> dict[str, str]:
    return {c.name: c.type for c in ws.profile.column_profiles}


def _na(ws: Workspace) -> tuple[str, ...]:
    return tuple(ws.dataset.options.na_values)


def _text(ws: Workspace, name: str) -> pd.Series:
    """The column as text, None for an empty cell."""
    na = _na(ws)
    return ws.dataset.frame[name].map(lambda v: None if is_null(v, na) else str(v))


def _numbers(ws: Workspace, name: str) -> pd.Series:
    cleaned = _text(ws, name).map(
        lambda v: v.replace(",", "").strip() if isinstance(v, str) else None
    )
    return pd.to_numeric(cleaned, errors="coerce")


def _dates(ws: Workspace, name: str) -> pd.Series:
    parsed = pd.to_datetime(_text(ws, name), format="ISO8601", errors="coerce", utc=False)
    return parsed.dt.tz_localize(None) if getattr(parsed.dt, "tz", None) is not None else parsed


def _ordered(ws: Workspace, name: str, kinds: dict[str, str]) -> pd.Series:
    """Values a column sorts and compares by: numbers, dates or lower-cased text."""
    kind = kinds[name]
    if kind in ("integer", "decimal"):
        return _numbers(ws, name)
    if kind in ("date", "datetime"):
        return _dates(ws, name)
    return _text(ws, name).map(lambda v: v.casefold() if isinstance(v, str) else None)


def _check_filters(raw: Any, kinds: dict[str, str]) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_FILTERS:
        raise DataViewError(f"Send at most {MAX_FILTERS} filters as a list.")
    out: list[dict[str, Any]] = []
    for f in raw:
        if not isinstance(f, dict):
            raise DataViewError("A filter must be an object with a column and a test.")
        name, test = f.get("column"), f.get("test")
        if not isinstance(name, str) or name not in kinds:
            raise DataViewError(f"There is no column {str(name)[:60]!r} to filter.")
        if test not in TESTS:
            raise DataViewError(f"Unknown filter test {str(test)[:30]!r}.")
        item: dict[str, Any] = {"column": name, "test": test}
        if test in ("in", "not_in"):
            values = f.get("values")
            ok = isinstance(values, list) and 1 <= len(values) <= MAX_VALUES
            if not ok or not all(isinstance(v, str) and 0 < len(v) <= MAX_TEXT for v in values):
                raise DataViewError(f"'{test}' needs 1 to {MAX_VALUES} values written as text.")
            item["values"] = list(values)
        elif test == "between":
            low, high = f.get("low"), f.get("high")
            for end in (low, high):
                if end is not None and (not isinstance(end, str) or not 0 < len(end) <= 40):
                    raise DataViewError("A 'between' end must be a short number or date.")
            if low is None and high is None:
                raise DataViewError("'between' needs a low end, a high end or both.")
            if kinds[name] not in ("integer", "decimal", "date", "datetime"):
                raise DataViewError(
                    f"{name} is not a number or date column, so 'between' does not apply."
                )
            item.update(low=low, high=high)
        elif test == "contains":
            value = f.get("value")
            if not isinstance(value, str) or not 0 < len(value) <= MAX_TEXT:
                raise DataViewError("'contains' needs some text to look for.")
            item["value"] = value
        out.append(item)
    return out


def _bound(ws: Workspace, name: str, text: str, kinds: dict[str, str]) -> Any:
    if kinds[name] in ("integer", "decimal"):
        try:
            number = float(text.replace(",", ""))
        except ValueError:
            raise DataViewError(f"{text!r} is not a number.") from None
        if not math.isfinite(number):
            raise DataViewError(f"{text!r} is not a finite number.")
        return number
    try:
        return pd.Timestamp(text)
    except (ValueError, TypeError):
        raise DataViewError(f"{text!r} is not a date; write it as YYYY-MM-DD.") from None


def _mask(ws: Workspace, filters: list[dict[str, Any]], kinds: dict[str, str]) -> pd.Series:
    keep = pd.Series(True, index=ws.dataset.frame.index)
    for f in filters:
        name, test = f["column"], f["test"]
        text = _text(ws, name)
        if test == "in":
            keep &= text.isin(f["values"])
        elif test == "not_in":
            keep &= ~text.isin(f["values"])  # an empty cell is not that value, so it stays
        elif test == "missing":
            keep &= text.isna()
        elif test == "present":
            keep &= text.notna()
        elif test == "contains":
            needle = f["value"].casefold()
            keep &= text.map(lambda v, n=needle: isinstance(v, str) and n in v.casefold())
        else:  # between
            values = _ordered(ws, name, kinds)
            hit = values.notna()
            if f.get("low") is not None:
                hit &= values >= _bound(ws, name, f["low"], kinds)
            if f.get("high") is not None:
                hit &= values <= _bound(ws, name, f["high"], kinds)
            keep &= hit
    return keep


def _search_mask(ws: Workspace, query: str) -> pd.Series:
    needle = query.casefold()
    frame = ws.dataset.frame
    na = _na(ws)
    hit = pd.Series(False, index=frame.index)
    for name in frame.columns:
        col = frame[name].map(lambda v: "" if is_null(v, na) else str(v).casefold())
        hit |= col.str.contains(needle, regex=False)
    return hit


def _selection(
    ws: Workspace,
    *,
    sort: str | None,
    descending: bool,
    query: str | None,
    filters: Any,
) -> tuple[pd.Index, list[dict[str, Any]]]:
    kinds = _kinds(ws)
    checked = _check_filters(filters, kinds)
    if sort is not None and sort not in kinds:
        raise DataViewError(f"There is no column {sort[:60]!r} to sort by.")
    if query is not None and len(query) > MAX_TEXT:
        raise DataViewError("The search text is too long.")
    keep = _mask(ws, checked, kinds)
    if query:
        keep &= _search_mask(ws, query)
    index = ws.dataset.frame.index[keep.to_numpy()]
    if sort is not None:
        keys = _ordered(ws, sort, kinds).loc[index]
        # empty cells last in both directions; ties keep the file order
        present = keys.notna()
        order = pd.DataFrame(
            {"k": keys, "n": np.arange(len(keys)), "p": present.to_numpy()}, index=index
        )
        order = order.sort_values(
            ["p", "k", "n"], ascending=[False, not descending, True], kind="stable"
        )
        index = order.index
    return index, checked


def _display(ws: Workspace, rows: pd.Index, names: list[str]) -> list[list[str]]:
    na = _na(ws)
    sub = ws.dataset.frame.loc[rows, names]
    return [["" if is_null(v, na) else str(v) for v in row] for row in sub.itertuples(index=False)]


def page(
    ws: Workspace,
    *,
    offset: int = 0,
    limit: int = 100,
    sort: str | None = None,
    descending: bool = False,
    query: str | None = None,
    filters: Any = None,
) -> dict[str, Any]:
    """One page of the working copy after the search and the filters, in the requested order."""
    if offset < 0 or not 1 <= limit <= MAX_LIMIT:
        raise DataViewError(f"Ask for 1 to {MAX_LIMIT} rows at a time, from row 0 on.")
    index, checked = _selection(ws, sort=sort, descending=descending, query=query, filters=filters)
    names = [str(c) for c in ws.dataset.frame.columns]
    chosen = index[offset : offset + limit]
    kinds = _kinds(ws)
    return {
        "columns": [{"name": n, "type": kinds[n]} for n in names],
        "row_ids": [int(i) for i in chosen],
        "rows": _display(ws, chosen, names),
        "matching": int(len(index)),
        "total": int(len(ws.dataset.frame)),
        "offset": offset,
        "limit": limit,
        "sort": sort,
        "descending": bool(descending),
        "filters": checked,
        "note": "A view of the working copy. These figures are not part of the independently checked results.",
    }


def export_frame(
    ws: Workspace,
    *,
    sort: str | None = None,
    descending: bool = False,
    query: str | None = None,
    filters: Any = None,
) -> pd.DataFrame:
    """Every row of the current view (up to ``EXPORT_ROWS``) as text, ready for a CSV."""
    index, _ = _selection(ws, sort=sort, descending=descending, query=query, filters=filters)
    if len(index) > EXPORT_ROWS:
        raise DataViewError(
            f"{len(index):,} rows match; a download holds at most {EXPORT_ROWS:,}. Filter further first."
        )
    names = [str(c) for c in ws.dataset.frame.columns]
    return pd.DataFrame(_display(ws, index, names), columns=names)


def column_summary(ws: Workspace, name: str) -> dict[str, Any]:
    """A quick look at one column of the working copy: its spread, or its most common values."""
    kinds = _kinds(ws)
    if name not in kinds:
        raise DataViewError(f"There is no column {name[:60]!r}.")
    kind = kinds[name]
    text = _text(ws, name)
    out: dict[str, Any] = {
        "column": name,
        "type": kind,
        "rows": int(len(text)),
        "missing": int(text.isna().sum()),
        "distinct": int(text.nunique(dropna=True)),
    }
    if kind in ("integer", "decimal"):
        nums = _numbers(ws, name).dropna()
        if len(nums):
            lo, hi = float(nums.min()), float(nums.max())
            counts, edges = np.histogram(
                nums.to_numpy(), bins=BINS if hi > lo else 1, range=(lo, hi if hi > lo else lo + 1)
            )
            out.update(
                numbers={
                    "min": lo,
                    "max": hi,
                    "mean": float(nums.mean()),
                    "median": float(nums.median()),
                },
                bins=[
                    {"low": float(edges[i]), "high": float(edges[i + 1]), "count": int(counts[i])}
                    for i in range(len(counts))
                ],
            )
    elif kind in ("date", "datetime"):
        stamps = _dates(ws, name).dropna()
        if len(stamps):
            months = stamps.dt.to_period("M").astype(str).value_counts().sort_index()
            out.update(
                dates={"min": stamps.min().isoformat(), "max": stamps.max().isoformat()},
                months=[{"month": m, "count": int(c)} for m, c in months.tail(36).items()],
            )
    top = text.dropna().value_counts().head(TOP_VALUES)
    out["top"] = [{"value": str(v), "count": int(c)} for v, c in top.items()]
    return out
