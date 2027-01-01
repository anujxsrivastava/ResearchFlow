"""The summary table's independent check recomputes every figure and the set of rows itself."""

from __future__ import annotations

import random

import pytest

from sie.workspace import start_session
from sie.workspace.verify import verify_result


def _csv() -> bytes:
    r = random.Random(1)
    rows = ["id,score,grade,joined,active,note,blank"]
    for i in range(60):
        rows.append(
            f"{i},{r.randint(1, 100)},{r.choice([1, 2, 3, 4, 5])}.5,"
            f"2024-{1 + i % 12:02d}-{1 + i % 28:02d},{r.choice(['true', 'False', 'TRUE'])},"
            f"{r.choice(['alpha', 'be', 'gamma delta', ''])},"
        )
    return ("\n".join(rows) + "\n").encode()


@pytest.fixture()
def parts():
    s = start_session(_csv(), "t.csv")
    item = next(i for i in s.workspace.items if i.planned.id == "describe")
    return s.workspace.dataset, item.planned.spec, item.result.table


def test_the_untouched_summary_is_verified(parts):
    ds, spec, table = parts
    v = verify_result(ds, spec, table)
    assert v.status == "verified", v.mismatches
    assert v.checks > 60


@pytest.mark.parametrize(
    "column", ["std", "p25", "p75", "distinct", "mean", "median", "min", "max"]
)
def test_a_wrong_figure_in_any_number_column_is_caught(parts, column):
    ds, spec, table = parts
    t = table.copy()
    t[column] = t[column].astype(object)
    t.loc[t["column"] == "score", column] = 999999
    v = verify_result(ds, spec, t)
    assert v.status == "unverified" and any("score" in m for m in v.mismatches)


@pytest.mark.parametrize("column", ["distinct", "min_length", "max_length", "mean_length"])
def test_a_wrong_text_figure_is_caught(parts, column):
    ds, spec, table = parts
    t = table.copy()
    t[column] = t[column].astype(object)
    t.loc[t["column"] == "note", column] = 999
    assert verify_result(ds, spec, t).status == "unverified"


def test_a_missing_column_row_is_caught(parts):
    ds, spec, table = parts
    for i in (0, len(table) - 1):
        assert verify_result(ds, spec, table.drop(table.index[i])).status == "unverified"


def test_an_extra_or_reordered_row_is_caught(parts):
    ds, spec, table = parts
    assert verify_result(ds, spec, table.iloc[::-1]).status == "unverified"
    import pandas as pd

    assert verify_result(ds, spec, pd.concat([table, table.iloc[[0]]])).status == "unverified"


def test_a_missing_metric_column_is_caught(parts):
    ds, spec, table = parts
    assert verify_result(ds, spec, table.drop(columns=["std"])).status == "unverified"


def test_a_column_relabelled_as_text_cannot_skip_the_number_checks(parts):
    ds, spec, table = parts
    t = table.copy()
    t.loc[t["column"] == "score", "type"] = "text"
    assert verify_result(ds, spec, t).status == "unverified"


def test_a_number_shown_where_none_belongs_is_caught(parts):
    ds, spec, table = parts
    t = table.copy()
    t["mean"] = t["mean"].astype(object)
    t.loc[t["column"] == "note", "mean"] = 5
    assert verify_result(ds, spec, t).status == "unverified"


def test_a_summary_of_chosen_columns_only_is_checked_against_those_columns():
    s = start_session(_csv(), "t.csv")
    step = s.ask("Describe score, grade")
    if step.kind == "unsupported":
        pytest.skip("no request wording for a partial summary")
    item = s.workspace.items[-1]
    assert item.verification.status == "verified", item.verification.mismatches


def test_a_summary_of_chosen_columns_is_verified_and_a_wrong_row_set_is_not():
    from sie.datasets.models import Describe
    from sie.datasets.run import run_operation

    s = start_session(_csv(), "t.csv")
    ds = s.workspace.dataset
    spec = Describe(columns=["grade", "score"])
    table = run_operation(ds, spec).table
    assert list(table["column"]) == ["score", "grade"]  # file column order
    assert verify_result(ds, spec, table).status == "verified"
    assert verify_result(ds, spec, table.iloc[:1]).status == "unverified"
