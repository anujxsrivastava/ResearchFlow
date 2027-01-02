"""The JSON-able state of a session for a page or an API client: display text only, no raw objects.

Unverified analyses carry their reason and no numbers, image or table, so nothing unchecked can be shown
as a result. Deterministic; no clock.
"""

from __future__ import annotations

from typing import Any

from sie.workspace.charts import MAX_BARS, MAX_POINTS, _number, display_number, themed
from sie.workspace.method import method_lines
from sie.workspace.modeling import ModelReport, shown_number
from sie.workspace.models import AnalysisItem
from sie.workspace.report import _cell, svg_data_uri
from sie.workspace.session import Session

VIEW_ROWS = 200  # table rows sent to the page; exports always carry every row


def _table(item: AnalysisItem) -> dict[str, Any]:
    frame = item.result.table
    rows = [[_cell(v)[0] for v in row] for row in frame.head(VIEW_ROWS).itertuples(index=False)]
    return {
        "columns": [str(c) for c in frame.columns],
        "rows": rows,
        "total_rows": len(frame),
        "truncated": len(frame) > VIEW_ROWS,
    }


def _group_candidates(columns: list[Any]) -> dict[str, Any]:
    """Columns whose values repeat across rows (a patient, a user, a site): rows sharing a value can be
    kept together when testing a model. ``suggested`` is an id-named one, which is where leakage hides."""
    from sie.workspace.modeling import MIN_GROUPS, _looks_like_id_name

    names = [
        c.name
        for c in columns
        if c.type in ("integer", "text") and MIN_GROUPS <= c.distinct <= 0.8 * c.non_null
    ]
    id_like = [n for n in names if _looks_like_id_name(n)]
    return {"candidates": names[:30], "suggested": id_like[0] if id_like else None}


def _group_column(spec: dict[str, Any]) -> str | None:
    """The data column a grouped result is split by (what a click on one group may keep), if there is one."""
    column = spec.get("column") if spec.get("op") == "value_counts" else spec.get("by")
    return column if isinstance(column, str) else None


def _plot(item: AnalysisItem) -> dict[str, Any] | None:
    """The numbers a bar or line chart draws, read from the same table and columns as the picture.

    The page draws its interactive chart from these, so hovering shows exactly the figure in the table.
    ``None`` when the picture itself is not a chart (a table-only result, a heatmap, too many points).
    """
    p = item.planned
    if p.chart not in ("bar", "line") or not p.x or not p.y:
        return None
    frame = item.result.table
    if p.x not in frame.columns or p.y not in frame.columns:
        return None
    limit = MAX_BARS if p.chart == "bar" else MAX_POINTS
    if p.chart == "line" and len(frame) > limit:
        return None
    shown = frame.head(limit)
    return {
        "kind": p.chart,
        "x": p.x,
        "y": p.y,
        "labels": [str(v) for v in shown[p.x].tolist()],
        "values": [_number(v) for v in shown[p.y].tolist()],
        "shown": ["" if _number(v) is None else display_number(v) for v in shown[p.y].tolist()],
        "total_rows": len(frame),
    }


def analysis_view(item: AnalysisItem, *, origin: str, request: str | None = None) -> dict[str, Any]:
    p = item.planned
    view_spec = p.spec.model_dump(mode="json")
    view: dict[str, Any] = {
        "id": p.id,
        "origin": origin,  # "starter" (chosen by fixed rules) or "asked" (from a request)
        "title": p.title,
        "chart": p.chart,
        "request": request,
        "spec": p.spec.model_dump(mode="json"),
        "exportable": item.exportable,
        "verification": {"status": item.verification.status, "reason": item.verification.reason},
        "error": item.error,
        "method": method_lines(view_spec, item.verification.status, item.verification.reason),
        "image": None,
        "png": False,
        "table": None,
    }
    if item.exportable:
        view["table"] = _table(item)
        view["result_sha256"] = item.result.provenance.result_sha256
        view["warnings"] = [str(w) for w in item.result.warnings]
        view["plot"] = _plot(item)
        view["group_column"] = _group_column(view["spec"]) if p.chart == "bar" else None
        if item.svg:
            view["image"] = svg_data_uri(item.svg)
            # fixed-look copies for the page's own light/dark switch (an image sees only the system theme)
            view["image_light"] = svg_data_uri(themed(item.svg, "light"))
            view["image_dark"] = svg_data_uri(themed(item.svg, "dark"))
            view["png"] = p.chart in (
                "bar",
                "line",
            )  # the PNG and PDF drawings cover these two kinds
    else:
        view["reason"] = (
            item.error
            or item.verification.reason
            or "; ".join(item.verification.mismatches[:3])
            or "not verified"
        )
    return view


def cleaning_view(session: Session) -> dict[str, Any]:
    ws = session.workspace
    check = ws.cleaning_verification
    return {
        "applied": [
            {"text": e["text"], "op": e["op"], "parameters": e["parameters"]}
            for e in ws.cleaning_steps
        ],
        "verification": check.to_dict() if check is not None else None,
        "rows_loaded": ws.original_rows,
        "rows_now": ws.profile.rows,
        "suggestions": [s.to_dict() for s in session.suggestions()],
        "can_undo": bool(session.cleaning),
        "note": "The loaded data is never changed. Cleaning is applied to a copy, one approved step "
        "at a time, and every step is listed here and in the report.",
    }


def model_view(
    run_id: str, report: ModelReport, source: str, request: str | None
) -> dict[str, Any]:
    """A model comparison for the page. Scores that failed their independent check are not included."""

    def num(v: float | int | None) -> str:
        return shown_number(v, source)

    view: dict[str, Any] = {
        "id": run_id,
        "request": request,
        "problem": report.problem,
        "why": report.why,
        "rows_used": report.rows_used,
        "features": report.features,
        "excluded": report.excluded,
        "evaluation": report.evaluation,
        "warnings": report.warnings,
        "limitations": report.limitations,
        "verification": {
            "status": report.verification.status,
            "reason": report.verification.reason,
        },
        "report_sha256": report.sha256(),
        "table": None,
        "best": None,
        "importance": [],
        "clusters": None,
    }
    if report.verification.status != "verified":
        view["reason"] = report.verification.reason or "not verified"
        return view
    view["best"] = report.best
    if report.problem == "classification":
        cols = ["Model", "Accuracy", "Precision", "Recall", "F1", "ROC-AUC"]
        keys = ["accuracy", "precision", "recall", "f1", "roc_auc"]
    elif report.problem == "regression":
        cols = ["Model", "RMSE", "MAE", "R squared"]
        keys = ["rmse", "mae", "r2"]
    else:
        cols, keys = ["Groups", "Silhouette", "Group sizes"], []
    if report.problem == "clustering":
        rows = [
            [num(m["k"]), num(m["silhouette"]), ", ".join(num(x) for x in m["sizes"])]
            for m in report.models
        ]
        view["clusters"] = {
            "k": report.clusters["k"] if report.clusters else None,
            "profiles": [
                {
                    "group": num(p["group"]),
                    "rows": num(p["rows"]),
                    "means": {k: num(v) for k, v in p["means"].items()},
                    "common": dict(p.get("common", {})),
                }
                for p in (report.clusters or {}).get("profiles", [])
            ],
        }
    else:
        rows = [
            [
                m["name"] + (" (best)" if m.get("best") else ""),
                *[num(m["metrics"][k]) for k in keys],
            ]
            for m in report.models
        ]
    view["table"] = {"columns": cols, "rows": rows}
    view["importance"] = [
        {"column": i["column"], "drop": num(i["drop"]), "spread": num(i["spread"])}
        for i in report.importance
    ]
    return view


def sample_view(sample: dict[str, Any] | None) -> dict[str, Any] | None:
    """The sample note for display (None when the whole file was used)."""
    if not sample:
        return None
    from sie.workspace.sampling import SampleNote

    note = SampleNote(
        **{
            k: sample[k]
            for k in (
                "rows_in_file",
                "rows_in_sample",
                "seed",
                "file_sha256",
                "file_bytes",
                "method",
            )
        }
    )
    return {**sample, "text": note.text()}


def session_view(session: Session) -> dict[str, Any]:
    ws = session.workspace
    asked: dict[str, str] = {}
    for s in session.steps:
        if s.analysis_id and s.kind in ("plan", "chart_change"):
            asked.setdefault(s.analysis_id, s.request)
    analyses = [analysis_view(i, origin="starter") for i in ws.items]
    analyses += [
        analysis_view(i, origin="asked", request=asked.get(i.planned.id)) for i in session.items
    ]
    return {
        "source": {
            "name": ws.source.name,
            "sha256": ws.source.sha256,
            "rows": ws.profile.rows,
            "columns": ws.profile.columns,
            "read_as": list(ws.read_as),
            "sheets": list(ws.sheets),
            "sheet": ws.sheet,
        },
        "sample": sample_view(ws.sample),
        "columns": [
            {"name": c.name, "type": c.type, "distinct": c.distinct, "non_null": c.non_null}
            for c in ws.profile.column_profiles
        ],
        "model_groups": _group_candidates(ws.profile.column_profiles),
        "cards": [
            {
                "id": c.id,
                "label": c.label,
                "value": c.value,
                "detail": c.detail if c.verified else f"{c.detail}; counted once, not re-counted",
                "checked": c.verified,
            }
            for c in ws.cards
            # the whole-file count and figures come from the sampling pass: shown, and said to be counted once
            if c.verified or c.id == "card_rows_in_file" or c.id.startswith("card_whole_")
        ],
        "findings": [{"severity": f.severity, "kind": f.kind, "text": f.text} for f in ws.findings],
        "analyses": analyses,
        "cleaning": cleaning_view(session),
        "models": [
            model_view(
                r.id,
                r.report,
                ws.source.sha256,
                next(
                    (x.request for x in session.steps if x.model and x.model.get("id") == r.id),
                    None,
                ),
            )
            for r in session.models
        ],
        "steps": [s.to_dict() for s in session.steps],
        "limitations": ws.limitations,
        "session_sha256": session.sha256(),
    }
