"""Plain-language requests: a total without a group, a percentage, the strongest correlations and the
same in Hinglish. Each answer is a typed, independently verified operation; nothing is guessed."""

from __future__ import annotations

import pandas as pd
import pytest

from sie.datasets.models import Overall, Share
from sie.datasets.run import run_operation
from sie.workspace import start_session
from sie.workspace.verify import verify_result


def _csv() -> bytes:
    rows = ["region,product,revenue,unit_price,quantity"]
    for i in range(24):
        rows.append(
            f"{'NS'[i % 2]},{['Pen', 'Ink', 'Pad'][i % 3]},{100 + i * 7 % 31},"
            f"{round(2 + i % 5 * 1.5, 2)},{1 + i % 4}"
        )
    return ("\n".join(rows) + "\n").encode()


FRAME = pd.read_csv(__import__("io").BytesIO(_csv()))
TOTAL = int(FRAME["revenue"].sum())


def item(s):
    return s.items[-1]


@pytest.mark.parametrize(
    "text",
    [
        "What is the total revenue?",
        "What's the total revenue",
        "Total revenue",
        "Sum revenue",
        "total of revenue",
        "how much revenue",
        "Revenue kitna hai?",
        "kul revenue",
        "revenue ka total",
        "revenue ka kul",
        "Show me the sum of revenue",
    ],
)
def test_a_total_needs_no_group_and_is_the_real_sum(text):
    s = start_session(_csv(), "t.csv")
    step = s.ask(text)
    assert step.kind == "plan", step.message
    row = item(s).result.table.iloc[0]
    assert row["revenue:sum"] == TOTAL and row["rows"] == 24
    assert item(s).verification.status == "verified"


def test_hinglish_average_and_a_unit_price_read_as_an_average():
    s = start_session(_csv(), "t.csv")
    assert s.ask("revenue ka average").kind == "plan"
    assert item(s).result.table.iloc[0]["revenue:mean"] == pytest.approx(FRAME["revenue"].mean())
    assert s.ask("revenue ka ausat").kind == "already_shown"
    s.ask("Unit Price kitna hai")  # name matched ignoring case and the space; a price is averaged
    assert item(s).planned.spec.metric == "unit_price:mean"
    assert any("ignoring spaces" in n for n in s.steps[-1].notes)


def test_a_text_column_cannot_be_totalled():
    s = start_session(_csv(), "t.csv")
    assert s.ask("What is the total product?").kind == "unsupported" and not s.items


def test_percentage_of_a_value_names_the_figure_and_is_checked():
    s = start_session(_csv(), "t.csv")
    step = s.ask("What percentage of revenue comes from Pen?")
    assert step.kind == "plan" and step.verification == "verified"
    pen = int(FRAME[FRAME["product"] == "Pen"]["revenue"].sum())
    assert step.message.startswith(f"Pen: {pen / TOTAL * 100:.1f}% of the total revenue")
    assert f"{pen} of {TOTAL}" in step.message
    table = item(s).result.table
    assert abs(table["share_pct"].astype(float).sum() - 100) < 1e-9
    assert any("found in column" in n for n in step.notes)
    assert s.ask("share of revenue from pen").kind == "already_shown"  # upper/lower case ignored


def test_percentage_by_a_column_and_unknown_values():
    s = start_session(_csv(), "t.csv")
    assert s.ask("Percentage of revenue by product").kind == "plan"
    assert s.ask("What percentage of revenue comes from Nowhere?").kind == "unsupported"
    assert s.ask("What percentage of product comes from Pen?").kind == "unsupported"


def test_a_value_in_two_columns_asks_which():
    data = b"a,b,amount\nx,y,1\ny,x,2\nx,x,3\ny,y,4\n"
    s = start_session(data, "t.csv")
    step = s.ask("percentage of amount from x")
    assert step.kind == "clarification" and len(step.options) == 2
    assert s.ask(step.options[0]).kind == "plan"


def test_a_plain_rate_of_a_non_zero_one_column_is_still_refused():
    s = start_session(_csv(), "t.csv")
    assert s.ask("rate of revenue by region").kind == "unsupported"


def test_strongest_correlations_and_named_columns():
    s = start_session(_csv(), "t.csv")
    step = s.ask("What are the strongest correlations?")
    assert step.kind in ("plan", "already_shown")
    step = s.ask("Correlation between revenue and quantity")
    assert step.kind == "plan" and item(s).verification.status == "verified"
    table = item(s).result.table
    assert len(table) == 1 and table.iloc[0]["coefficient"] == pytest.approx(
        FRAME["revenue"].corr(FRAME["quantity"])
    )
    assert s.ask("Correlation between revenue and product").kind == "unsupported"
    assert s.ask("Correlation between revenue").kind == "unsupported"


def test_the_new_operations_are_independently_checked():
    s = start_session(_csv(), "t.csv")
    ds = s.workspace.dataset
    total = Overall(metric="revenue:sum")
    table = run_operation(ds, total).table
    assert verify_result(ds, total, table).status == "verified"
    bad = table.copy()
    bad["revenue:sum"] = bad["revenue:sum"].astype(object)
    bad.loc[0, "revenue:sum"] = TOTAL + 1
    assert verify_result(ds, total, bad).status == "unverified"
    assert verify_result(ds, total, table.drop(columns=["rows"])).status == "unverified"
    share = Share(by="product", measure="revenue")
    shares = run_operation(ds, share).table
    assert verify_result(ds, share, shares).status == "verified"
    worse = shares.copy()
    worse["share_pct"] = worse["share_pct"].astype(object)
    worse.loc[0, "share_pct"] = 99.0
    assert verify_result(ds, share, worse).status == "unverified"
    assert verify_result(ds, share, shares.iloc[:-1]).status == "unverified"


def test_a_share_of_negative_values_is_refused():
    s = start_session(b"g,v\na,5\nb,-2\nb,1\n", "t.csv")
    assert s.ask("Percentage of v by g").kind == "unsupported"


def test_totals_ignore_empty_cells_and_say_how_many_rows_counted():
    s = start_session(b"g,v\na,5\nb,\nb,1\nc,2\n", "t.csv")
    assert s.ask("total v").kind == "plan"
    row = item(s).result.table.iloc[0]
    assert (row["rows"], row["rows with v"], row["v:sum"]) == (4, 3, 8)
    assert item(s).verification.status == "verified"


def test_a_look_alike_column_name_is_never_matched():
    s = start_session(_csv(), "t.csv")
    assert s.ask("total rev\u200benue").kind == "unsupported"
