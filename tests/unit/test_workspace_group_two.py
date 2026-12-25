"""'by region and product': one group per combination, checked by the independent verifier; and honest
answers for 'show outliers' and 'why' instead of a bare 'could not read'."""

from __future__ import annotations

import pandas as pd
import pytest
from test_workspace_core import SALES

from sie.workspace import replay, start_session


def test_two_columns_give_one_row_per_combination_with_hand_computed_sums():
    s = start_session(SALES, "s.csv")
    step = s.ask("Sum units by region and product")
    assert step.kind == "plan" and step.verification == "verified"
    table = s.items[-1].result.table
    got = {(r["region"], r["product"]): r["units:sum"] for _, r in table.iterrows()}
    # North A 2+2, North B 3, South A 5 (blank skipped), South B 6, East B 1, empty region B 4
    assert got == {
        ("North", "A"): 4, ("North", "B"): 3, ("South", "A"): 5,
        ("South", "B"): 6, ("East", "B"): 1, ("(null)", "B"): 4,
    }  # fmt: skip
    assert table["units:sum"].tolist() == sorted(table["units:sum"].tolist(), reverse=True)
    assert s.items[-1].planned.chart == "table"


def test_it_agrees_with_pandas_and_accepts_a_comma():
    s = start_session(SALES, "s.csv")
    s.ask("Average revenue by product, region")
    table = s.items[-1].result.table
    frame = pd.read_csv(pd.io.common.BytesIO(SALES))
    frame["region"] = frame["region"].fillna(
        "(null)"
    )  # the tool keeps the empty group, pandas drops it
    want = frame.groupby(["product", "region"])["revenue"].mean().to_dict()
    got = {(r["product"], r["region"]): r["revenue:mean"] for _, r in table.iterrows()}
    assert got == pytest.approx(want)


def test_three_columns_are_the_most_and_bad_names_are_said_in_words():
    s = start_session(SALES, "s.csv")
    assert s.ask("Sum units by region and product and units").kind in ("plan", "unsupported")
    assert "named twice" in s.ask("Sum units by region and region").message
    assert "nothing" in s.ask("Sum units by region and nothing").message
    assert "date" in s.ask("Sum units by region and sold_on").message
    assert "at most" in s.ask("Sum units by region and product and region and units").message


def test_a_single_column_still_works_the_same_and_the_session_replays():
    s = start_session(SALES, "s.csv")
    s.ask("Sum units by region")
    s.ask("Sum units by region and product")
    assert replay(SALES, "s.csv", s.history()).sha256() == s.sha256()


def test_outlier_and_why_questions_get_a_useful_answer():
    s = start_session(SALES, "s.csv")
    out = s.ask("Show outliers in units").message
    assert "Data tab" in out and "Flag outliers" in out
    why = s.ask("Why is North low?").message
    assert "cannot say why" in why and "region and product" in why
