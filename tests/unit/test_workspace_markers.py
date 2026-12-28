"""'-' and 'N/A' as empty, $ columns with N/A, free text, and the second check of the data findings."""

from __future__ import annotations

import pytest
from test_workspace_data_findings import _gap_table, _outlier_table

from sie.datasets import Limits, LoadOptions, open_dataset, profile
from sie.workspace import cleaning as cl
from sie.workspace import findings_check
from sie.workspace.clean_verify import verify_cleaning
from sie.workspace.session import start_session


def _table() -> str:
    rows = ["id,amount_text,note,free_text,grade"]
    for i in range(40):
        amt = "N/A" if i % 9 == 0 else f'"${i},200.50"'
        note = "-" if i % 5 == 0 else "ok"
        free = "" if i % 10 == 0 else f"some long comment number {i}"
        rows.append(f"{i},{amt},{note},{free},{'abc'[i % 3]}")
    return "\n".join(rows) + "\n"


def _ds():
    return open_dataset(_table().encode(), "t.csv", LoadOptions(), Limits())


def _got(ds):
    return {x.id: x for x in cl.suggest(ds, profile(ds), "sha")}


def test_markers_become_empty_and_are_counted():
    ds = _ds()
    out = cl.apply_steps(ds, [cl.TreatAsEmpty(column="note")])
    col = out.dataset.frame["note"].tolist()
    assert sum(cl._null(v, out.dataset) for v in col) == 8 and col.count("ok") == 32
    assert out.entries[0]["markers"] == ["-"]
    assert "8 note cells ('-') became empty" in cl.describe(out.entries[0], "sha")


def test_markers_are_case_and_space_insensitive_and_real_text_is_kept():
    ds = open_dataset(
        b"c\n N/A \nn/a\nNull\nnone\nNaNa\nbanana\n-\n--\n", "t.csv", LoadOptions(), Limits()
    )
    out = cl.apply_steps(ds, [cl.TreatAsEmpty(column="c")])
    assert [v for v in out.dataset.frame["c"].tolist() if not cl._null(v, out.dataset)] == [
        "NaNa",
        "banana",
    ]


def test_a_dollar_column_with_na_gets_one_number_suggestion_and_converts():
    ds = _ds()
    got = _got(ds)
    sug = got["text_to_number:amount_text"]
    assert sug.step.markers and sug.step.symbols and "N/A" in sug.label
    out = cl.apply_steps(ds, [sug.step])
    vals = out.dataset.frame["amount_text"].tolist()
    assert vals[1] == 1200.5 and cl._null(vals[0], out.dataset)
    assert "treat_as_empty:amount_text" not in got


def test_a_text_column_with_markers_gets_the_empty_suggestion():
    got = _got(_ds())
    assert got["treat_as_empty:note"].step == cl.TreatAsEmpty(column="note")
    assert "treat_as_empty:grade" not in got and "treat_as_empty:id" not in got


def test_both_steps_pass_the_independent_check():
    ds = _ds()
    steps = [
        cl.TreatAsEmpty(column="note"),
        cl.TextToNumber(
            column="amount_text", decimal=".", thousands=",", symbols=True, markers=True
        ),
    ]
    out = cl.apply_steps(ds, steps)
    assert verify_cleaning(ds, steps, out.dataset, out.entries).status == "verified"
    out.dataset.frame.loc[0, "note"] = "-"  # put one marker back: the check must notice
    assert verify_cleaning(ds, steps, out.dataset, out.entries).status != "verified"


def test_free_text_with_gaps_is_offered_as_a_your_call_removal():
    got = _got(_ds())
    sug = got["drop_column:free_text"]
    assert sug.optional is True
    assert "drop_column:grade" not in got and "drop_column:note" not in got


def test_data_findings_are_still_reported_when_the_second_check_agrees():
    ws = start_session(_outlier_table().encode(), "t.csv").workspace
    assert [f for f in ws.findings if "much higher" in f.text]
    ws = start_session(_gap_table(True).encode(), "t.csv").workspace
    assert [f for f in ws.findings if "not spread evenly" in f.text]


def test_a_disagreement_withholds_the_statement_and_says_so(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(findings_check, "outliers_agree", lambda *a, **k: False)
    monkeypatch.setattr("sie.workspace.findings.outliers_agree", lambda *a, **k: False)
    ws = start_session(_outlier_table().encode(), "t.csv").workspace
    assert not [f for f in ws.findings if "much higher" in f.text]
    assert [f for f in ws.findings if "second check" in f.text and "amount" in f.text]
    monkeypatch.setattr("sie.workspace.findings.gap_agrees", lambda *a, **k: False)
    ws = start_session(_gap_table(True).encode(), "t.csv").workspace
    assert not [f for f in ws.findings if "not spread evenly" in f.text]
    assert [f for f in ws.findings if "second check" in f.text and "age" in f.text]


def test_the_second_check_itself_catches_a_wrong_number():
    ds = open_dataset(_outlier_table().encode(), "t.csv", LoadOptions(), Limits())
    amounts = [100 + i % 50 for i in range(99)] + [123875]
    import statistics

    good = {
        "lo": 0.0, "hi": 0.0, "k": 1, "x": 123875.0,
        "mean": sum(amounts) / 100, "median": statistics.median(amounts),
    }  # fmt: skip
    import numpy as np

    q1, q3 = np.percentile(amounts, [25, 75])
    good["lo"], good["hi"] = q1 - 3 * (q3 - q1), q3 + 3 * (q3 - q1)
    assert findings_check.outliers_agree(ds, "amount", 3.0, good)
    assert not findings_check.outliers_agree(ds, "amount", 3.0, {**good, "k": 2})
    assert not findings_check.outliers_agree(ds, "amount", 3.0, {**good, "mean": good["mean"] + 1})
