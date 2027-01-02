"""Plain-language findings. Rule based; no model. Every number is a figure (``figs``), so a finding
template holds no digits of its own. Correlation is described as association only."""

from __future__ import annotations

import math
from typing import Any

from sie.datasets.models import Dataset, OperationError, ProfileResult
from sie.workspace import figs
from sie.workspace.autoplan import _id_name, _name_rank
from sie.workspace.autoplan import _numeric as _analysable_numbers
from sie.workspace.cleaning import OUTLIER_K, _null, _numeric_values, fences
from sie.workspace.figs import Figure
from sie.workspace.findings_check import gap_agrees, outliers_agree
from sie.workspace.models import AnalysisItem, Finding

MAX_PER_KIND = 3
STRENGTH = ((0.7, "strong"), (0.3, "moderate"), (0.0, "weak"))  # |r| thresholds, documented


def pretty_metric(metric: str) -> str:
    """``revenue:sum`` -> ``sum of revenue``; ``rows`` -> ``number of rows``."""
    if metric == "rows":
        return "number of rows"
    column, _, function = metric.rpartition(":")
    return f"{function} of {column}"


SMALL_ROWS = 100  # fewer rows than this: summaries and model scores are noisy
MANY_VALUES = 20  # a text column with more distinct values than this is high-cardinality


class _Builder:
    def __init__(self) -> None:
        self.items: list[Finding] = []

    def add(
        self,
        kind: str,
        severity: str,
        template: str,
        source: str,
        figures: list[Figure],
        values: dict[str, str] | None = None,
    ) -> None:
        by_id = {f.id: f for f in figures}
        vals = dict(values or {})
        fid = f"finding_{len(self.items) + 1}"
        self.items.append(
            Finding(
                id=fid,
                kind=kind,  # type: ignore[arg-type]
                severity=severity,  # type: ignore[arg-type]
                template=template,
                text=figs.render_template(template, by_id, vals),
                source=source,
                figures=[f.model_dump(mode="json") for f in figures],
                values=vals,
            )
        )


def quality_findings(profile: ProfileResult, file_sha256: str, b: _Builder) -> None:
    def ff(fid: str, value: Any, label: str, decimals: int = 0, unit: str = "") -> Figure:
        return figs.file_figure(
            fid, value, label=label, file_sha256=file_sha256, decimals=decimals, unit=unit
        )

    if profile.rows == 0:
        b.add(
            "quality",
            "warning",
            "The file has a header but no data rows, so nothing can be analysed.",
            "profile",
            [],
        )
        return
    if profile.duplicate_rows:
        b.add(
            "quality", "warning",
            "{F:dups} rows repeat an earlier row exactly. They were not removed.", "profile",
            [ff("dups", profile.duplicate_rows, "duplicate rows")],
        )  # fmt: skip
    gaps = sorted(
        (c for c in profile.column_profiles if c.nulls and c.type != "empty"),
        key=lambda c: (-c.nulls, c.name),
    )
    for c in gaps[:MAX_PER_KIND]:
        b.add(
            "quality", "warning" if c.null_share >= 0.1 else "info",
            "Column {V:col} has no value in {F:n} rows ({F:p} of all rows). Those rows are left out of calculations on it.",
            "profile",
            [ff("n", c.nulls, f"missing in {c.name}"), ff("p", c.null_share * 100, f"missing share of {c.name}", 1, "%")],
            {"col": c.name},
        )  # fmt: skip
    for name in profile.empty_columns[:MAX_PER_KIND]:
        b.add("quality", "warning", "Column {V:col} is empty.", "profile", [], {"col": name})
    for name in profile.constant_columns[:MAX_PER_KIND]:
        b.add(
            "quality",
            "info",
            "Column {V:col} has the same value in every row.",
            "profile",
            [],
            {"col": name},
        )
    for c in [c for c in profile.column_profiles if c.type == "mixed"][:MAX_PER_KIND]:
        b.add(
            "quality", "warning",
            "Column {V:col} mixes value types, so it is not used in calculations. {V:hint}", "profile", [],
            {"col": c.name, "hint": next((h for h in c.hints if h.startswith("mixed")), "")},
        )  # fmt: skip
    shown = 0
    for c in profile.column_profiles:
        for hint in c.hints:
            if hint.startswith("mixed types") or shown >= 5:
                continue
            b.add(
                "quality",
                "warning",
                "Column {V:col}: {V:hint}",
                "profile",
                [],
                {"col": c.name, "hint": hint},
            )
            shown += 1
    if profile.rows < SMALL_ROWS:
        b.add(
            "quality", "info",
            "Only {F:n} rows: summaries from so little data are noisy, and a model's score would be a rough estimate.",
            "profile", [ff("n", profile.rows, "rows")],
        )  # fmt: skip
    if profile.columns > profile.rows:
        b.add(
            "quality", "info",
            "{F:c} columns but only {F:n} rows: with more columns than rows a model can memorise the rows, so scores need extra care.",
            "profile", [ff("c", profile.columns, "columns"), ff("n", profile.rows, "rows")],
        )  # fmt: skip
    many = [
        c
        for c in profile.column_profiles
        if c.type == "text"
        and c.null_share < 0.5  # a mostly empty column is left out of models anyway
        and MANY_VALUES < c.distinct < 0.9 * profile.rows
    ]
    for c in many[:MAX_PER_KIND]:
        b.add(
            "quality", "info",
            "Column {V:col} has {F:d} different values. A model keeps the most common ones apart and groups the rest as 'other'; free text (sentences) is left out.",
            "profile", [ff("d", c.distinct, f"distinct values of {c.name}")], {"col": c.name},
        )  # fmt: skip
    dates = [c for c in profile.column_profiles if c.type in ("date", "datetime")]
    if dates and profile.rows >= SMALL_ROWS:
        b.add(
            "quality", "info",
            "Column {V:col} holds dates. If the rows are a history, ask to predict over time so the test uses the latest rows, not random ones.",
            "profile", [], {"col": dates[0].name},
        )  # fmt: skip
    for note in profile.notes[:MAX_PER_KIND]:
        count = note.get("count")
        if isinstance(count, int) and not isinstance(count, bool):
            b.add(
                "quality", "info", "Loader note {V:code}: {F:n} occurrences.", "profile",
                [ff("n", count, "loader note count")], {"code": str(note.get("code", ""))},
            )  # fmt: skip


MIN_NUMBERS = 8  # fewer numbers than this: no outlier talk
SKEW_GAP = 0.25  # the mean is this far (as a share of the median) from the median
MIN_GROUP_ROWS = 10
MIN_Z = 3.0  # how clearly a group's share of gaps must differ from everyone else's
MAX_GROUP_VALUES = 12


def _mid(values: list[float]) -> float:
    s = sorted(values)
    k = len(s)
    return s[k // 2] if k % 2 else (s[k // 2 - 1] + s[k // 2]) / 2


def data_findings(ds: Dataset, profile: ProfileResult, file_sha256: str, b: _Builder) -> None:
    """What the profile alone cannot say: extreme values that pull an average, and gaps that are not
    random. Descriptive only; nothing is changed and no cause is claimed."""

    def ff(fid: str, value: Any, label: str, decimals: int = 0, unit: str = "") -> Figure:
        return figs.file_figure(
            fid, value, label=label, file_sha256=file_sha256, decimals=decimals, unit=unit
        )

    def dec(value: float) -> int:
        return figs.decimals_for(value)

    found: list[tuple[float, str, list[float]]] = []
    disagreed: list[str] = []
    for name in _analysable_numbers(profile):
        try:
            values = [v for v in _numeric_values(ds, name) if v is not None]
        except OperationError:
            continue
        if len(values) < MIN_NUMBERS:
            continue
        fence = fences(values, OUTLIER_K)
        if fence is None:
            continue
        far = [v for v in values if v < fence[0] or v > fence[1]]
        if not far:
            continue
        mean, median = sum(values) / len(values), _mid(values)
        gap = abs(mean - median) / abs(median) if median else (1.0 if mean else 0.0)
        found.append(
            (gap, name, [mean, median, fence[0], fence[1], float(len(far)), max(far, key=abs)])
        )
    for gap, name, (mean, median, lo, hi, k, extreme) in sorted(found, key=lambda t: (-t[0], t[1]))[
        :MAX_PER_KIND
    ]:
        if not outliers_agree(
            ds, name, OUTLIER_K,
            {"lo": lo, "hi": hi, "k": k, "x": extreme, "mean": mean, "median": median},
        ):  # fmt: skip
            disagreed.append(name)
            continue
        lie = "value lies" if k == 1 else "values lie"
        figures = [
            ff("k", int(k), f"values of {name} far from the rest"),
            ff("lo", lo, f"low edge of the usual range of {name}", dec(lo)),
            ff("hi", hi, f"high edge of the usual range of {name}", dec(hi)),
            ff("x", extreme, f"most extreme value of {name}", dec(extreme)),
        ]
        if gap > SKEW_GAP:
            figures += [
                ff("mean", mean, f"average of {name}", 2),
                ff("med", median, f"middle value (median) of {name}", dec(median)),
            ]
            b.add(
                "quality", "warning",
                "Column {V:col}: the average ({F:mean}) is {V:dir} than the middle value ({F:med}) because {F:k} {V:lie} far outside the usual range ({F:lo} to {F:hi}); the most extreme is {F:x}. Use the median for a typical value, or check those rows first.",
                "profile", figures, {"col": name, "dir": "much higher" if mean > median else "much lower", "lie": lie},
            )  # fmt: skip
        else:
            b.add(
                "quality", "info",
                "Column {V:col} has {F:k} {V:lie} far outside the usual range ({F:lo} to {F:hi}); the most extreme is {F:x}. {V:they} the average, but check they are real.",
                "profile", figures, {"col": name, "lie": lie, "they": "It barely moves" if k == 1 else "They barely move"},
            )  # fmt: skip
    _missing_pattern(ds, profile, ff, b, disagreed)
    for name in disagreed:
        b.add(
            "quality", "info",
            "A second check of column {V:col} did not agree with the first, so no statement about its extreme values or gaps is made.",
            "profile", [], {"col": name},
        )  # fmt: skip


def _missing_pattern(
    ds: Dataset, profile: ProfileResult, ff: Any, b: _Builder, disagreed: list[str]
) -> None:
    gappy = sorted(
        (
            c
            for c in profile.column_profiles
            if 0 < c.null_share < 0.6 and c.nulls >= MIN_GROUP_ROWS // 2
        ),
        key=lambda c: (-c.nulls, c.name),
    )[:6]
    groups = [
        c
        for c in profile.column_profiles
        if c.type == "text" and 2 <= c.distinct <= MAX_GROUP_VALUES and c.null_share < 0.2
    ][:8]
    frame, reported = ds.frame, 0
    for a in gappy:
        if reported >= MAX_PER_KIND:
            return
        empty = [_null(v, ds) for v in frame[a.name].tolist()]
        total, miss = len(empty), sum(empty)
        best: tuple[float, str, str, int, int] | None = None
        for g in groups:
            if g.name == a.name:
                continue
            labels = [None if _null(v, ds) else str(v) for v in frame[g.name].tolist()]
            counts: dict[str, list[int]] = {}
            for lab, e in zip(labels, empty, strict=True):
                if lab is not None:
                    c = counts.setdefault(lab, [0, 0])
                    c[0] += 1
                    c[1] += e
            for lab, (n_g, m_g) in counts.items():
                n_rest, m_rest = total - n_g, miss - m_g
                if n_g < MIN_GROUP_ROWS or n_rest < MIN_GROUP_ROWS:
                    continue
                p_g, p_rest = m_g / n_g, m_rest / n_rest
                pooled = miss / total
                se = math.sqrt(pooled * (1 - pooled) * (1 / n_g + 1 / n_rest))
                if se == 0 or p_g <= p_rest:
                    continue
                z = (p_g - p_rest) / se
                if z >= MIN_Z and p_g >= 2 * p_rest and (best is None or z > best[0]):
                    best = (z, g.name, lab, n_g, m_g)
        if best:
            _, by, lab, n_g, m_g = best
            if not gap_agrees(
                ds, a.name, by, lab, {"n": n_g, "m": m_g, "total": total, "miss": miss}
            ):
                disagreed.append(a.name)
                continue
            b.add(
                "quality", "warning",
                "Column {V:col} is empty in {F:p} of the rows where {V:by} is {V:val}, against {F:q} of all rows. The gaps are not spread evenly, so filling them with one typical value (or dropping those rows) can bias results for that group.",
                "profile",
                [
                    ff("p", m_g * 100 / n_g, f"share of {a.name} empty where {by} is {lab}", 1, "%"),
                    ff("q", miss * 100 / total, f"share of {a.name} empty overall", 1, "%"),
                ],
                {"col": a.name, "by": by, "val": lab},
            )  # fmt: skip
            reported += 1


def _value_counts(item: AnalysisItem, b: _Builder) -> None:
    table = item.result.table
    shown = table[table["value"] != "(other)"]
    if shown.empty:
        return
    top = shown.iloc[0]
    col = item.planned.spec.column
    figures = [
        figs.operation_figure(
            "n", top["count"], label=f"rows with the most common {col}", result=item.result
        ),
    ]
    template = "The most common {V:col} is {V:val}, in {F:n} rows"
    if "share" in table.columns and top["share"] is not None:
        figures.append(
            figs.operation_figure(
                "p",
                top["share"] * 100,
                label="share of rows",
                result=item.result,
                decimals=1,
                unit="%",
            )
        )
        template += " ({F:p} of all rows)"
    b.add(
        "result",
        "info",
        template + ".",
        item.planned.id,
        figures,
        {"col": col, "val": str(top["value"])},
    )


def _top_n(item: AnalysisItem, b: _Builder) -> None:
    table, spec = item.result.table, item.planned.spec
    if table.empty or table.iloc[0][spec.metric] is None:
        return
    top = table.iloc[0]
    value = top[spec.metric]
    fig = figs.operation_figure(
        "v", value, label=spec.metric, result=item.result, decimals=figs.decimals_for(value)
    )
    b.add(
        "result", "info", "Within {V:by}, the group {V:key} has the highest {V:metric}: {F:v}.", item.planned.id, [fig],
        {"by": spec.by, "key": str(top[spec.by]), "metric": pretty_metric(spec.metric)},
    )  # fmt: skip
    if item.result.extra.get("tied_at_cutoff"):
        b.add(
            "result",
            "warning",
            "Groups tie at the cutoff, so more groups than requested are listed.",
            item.planned.id,
            [],
        )


def _time_trend(item: AnalysisItem, b: _Builder) -> None:
    table, spec = item.result.table, item.planned.spec
    metric = spec.metric if spec.metric != "rows" else "rows"
    live = table[table[metric].notna()] if len(table) else table
    if len(live) >= 2:
        first, last = live.iloc[0], live.iloc[-1]
        figures = [
            figs.operation_figure(
                "a",
                first[metric],
                label=f"{metric} in {first['period']}",
                result=item.result,
                decimals=figs.decimals_for(first[metric]),
            ),
            figs.operation_figure(
                "z",
                last[metric],
                label=f"{metric} in {last['period']}",
                result=item.result,
                decimals=figs.decimals_for(last[metric]),
            ),
        ]
        b.add(
            "result", "info", "The {V:metric} was {F:a} in {V:p1} and {F:z} in {V:p2}. This describes the values, not a cause.",
            item.planned.id, figures, {"metric": pretty_metric(metric), "p1": str(first["period"]), "p2": str(last["period"])},
        )  # fmt: skip
    empty = int((table["rows"] == 0).sum()) if len(table) else 0
    if empty:
        b.add(
            "result", "warning", "{F:k} periods in the range have no rows; they are shown as gaps, not as zero.",
            item.planned.id, [figs.operation_figure("k", empty, label="periods without rows", result=item.result)],
        )  # fmt: skip


def _correlation(item: AnalysisItem, b: _Builder) -> None:
    table = item.result.table
    usable = [
        (r, abs(float(r["coefficient"])))
        for _, r in table.iterrows()
        if r["coefficient"] is not None and not math.isnan(float(r["coefficient"]))
    ]
    if not usable:
        return
    row, size = max(usable, key=lambda t: (t[1], str(t[0]["a"]), str(t[0]["b"])))
    strength = next(word for limit, word in STRENGTH if size >= limit)
    direction = "positive" if float(row["coefficient"]) >= 0 else "negative"
    b.add(
        "result", "info",
        "{V:a} and {V:b} have a {V:strength} {V:direction} correlation of {F:r} over {F:n} rows. Correlation shows association, not cause.",
        item.planned.id,
        [
            figs.operation_figure("r", row["coefficient"], label="correlation coefficient", result=item.result, decimals=2),
            figs.operation_figure("n", row["n_used"], label="rows used", result=item.result),
        ],
        {"a": str(row["a"]), "b": str(row["b"]), "strength": strength, "direction": direction},
    )  # fmt: skip


_RESULT = {
    "value_counts": _value_counts,
    "top_n": _top_n,
    "time_trend": _time_trend,
    "correlation": _correlation,
}


def sample_findings(
    sample: dict[str, Any], profile: ProfileResult, file_sha256: str, b: _Builder
) -> None:
    """Say so when the whole file holds a larger value than the sample does: the sample then misses the
    biggest rows, and a total computed on it is short. Compares the exact whole-file maximum (from the
    sampling pass) with the sample's own maximum."""
    from decimal import Decimal, InvalidOperation

    by_name = {c.name: c for c in profile.column_profiles}
    shown = 0
    for col in sorted(
        sample.get("columns") or [], key=lambda c: (_name_rank(c["column"]), c["column"])
    ):
        name, seen = col["column"], by_name.get(col["column"])
        if seen is None or seen.max is None or _id_name(name) or shown >= 2:
            continue
        try:
            file_max, sample_max = Decimal(col["max"]), Decimal(str(seen.max))
        except (InvalidOperation, TypeError):
            continue
        if file_max <= sample_max:
            continue
        shown += 1
        figures = [
            figs.file_figure(
                f"fmax_{shown}", float(file_max), label=f"largest {name} in the whole file",
                file_sha256=file_sha256, decimals=figs.decimals_for(float(file_max)),
            ),
            figs.file_figure(
                f"smax_{shown}", float(sample_max), label=f"largest {name} in the sample",
                file_sha256=file_sha256, decimals=figs.decimals_for(float(sample_max)),
            ),
            figs.file_figure(
                f"ftot_{shown}", float(Decimal(col["sum"])), label=f"total of {name} in the whole file",
                file_sha256=file_sha256, decimals=figs.decimals_for(float(Decimal(col["sum"]))),
            ),
        ]  # fmt: skip
        b.add(
            "quality", "warning",
            f"Column {{V:col}}: the largest value in the whole file is {{F:fmax_{shown}}}, but the largest in the sample is {{F:smax_{shown}}}, so the biggest rows are not in the sample. Totals here describe the sample only; the whole-file total is {{F:ftot_{shown}}} (one pass, not re-counted).",
            "profile", figures, {"col": name},
        )  # fmt: skip


def build_findings(
    profile: ProfileResult,
    file_sha256: str,
    items: list[AnalysisItem],
    ds: Dataset | None = None,
    sample: dict[str, Any] | None = None,
) -> list[Finding]:
    b = _Builder()
    quality_findings(profile, file_sha256, b)
    if sample:
        sample_findings(sample, profile, file_sha256, b)
    if ds is not None and profile.rows:
        data_findings(ds, profile, file_sha256, b)
    for item in items:
        if item.result is None:
            b.add(
                "quality",
                "warning",
                "Analysis {V:title} could not be run: {V:why}",
                item.planned.id,
                [],
                {"title": item.planned.title, "why": item.error},
            )
            continue
        if item.verification.status != "verified":
            b.add(
                "quality",
                "warning",
                "Analysis {V:title} could not be verified independently and is not reported.",
                item.planned.id,
                [],
                {"title": item.planned.title},
            )
            continue
        handler = _RESULT.get(item.planned.spec.op)
        if handler:
            handler(item, b)
    return b.items
