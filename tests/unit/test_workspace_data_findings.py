"""Findings that need the values: extreme numbers that distort an average, and gaps that are not random."""

from __future__ import annotations

from sie.workspace import figs
from sie.workspace.session import start_session


def _findings(csv: str):
    return start_session(csv.encode(), "t.csv").workspace.findings


def _outlier_table() -> str:
    # amount: 100..199 repeated, plus one 123875: median stays near 150, the mean is dragged up
    rows = ["id,amount"] + [f"{i},{100 + i % 50}" for i in range(99)] + ["99,123875"]
    return "\n".join(rows) + "\n"


def test_an_average_pulled_by_extreme_values_is_called_out_with_the_median():
    hit = [f for f in _findings(_outlier_table()) if "much higher" in f.text]
    assert len(hit) == 1 and hit[0].severity == "warning" and "amount" in hit[0].text
    by_id = {f["id"]: {**f, "value": float(f["value"])} for f in hit[0].figures}
    assert by_id["k"]["value"] == 1 and by_id["x"]["value"] == 123875
    assert "1 value lies far" in hit[0].text
    amounts = [100 + i % 50 for i in range(99)] + [123875]
    assert abs(by_id["mean"]["value"] - sum(amounts) / 100) < 1e-6
    assert by_id["med"]["value"] == sorted(amounts)[49] / 2 + sorted(amounts)[50] / 2


def test_outliers_that_barely_move_the_average_are_only_a_note():
    rows = ["id,amount"] + [f"{i},{1000 + i % 50}" for i in range(99)] + ["99,1400"]
    got = [f for f in _findings("\n".join(rows) + "\n") if "far outside" in f.text]
    assert got and all(f.severity == "info" for f in got)


def test_clean_numbers_produce_no_outlier_finding():
    rows = ["id,amount"] + [f"{i},{100 + i % 50}" for i in range(100)]
    assert not [f for f in _findings("\n".join(rows) + "\n") if "far outside" in f.text]


def _gap_table(uneven: bool) -> str:
    rows = ["id,region,age"]
    for i in range(200):
        region = "West" if i % 4 == 0 else "East"
        gap = (region == "West" and i % 8 < 6) if uneven else (i % 5 == 0)
        rows.append(f"{i},{region},{'' if gap else 20 + i % 40}")
    return "\n".join(rows) + "\n"


def test_gaps_concentrated_in_one_group_are_reported_with_both_shares():
    hit = [f for f in _findings(_gap_table(True)) if "not spread evenly" in f.text]
    assert len(hit) == 1 and "region is West" in hit[0].text
    shares = {f["id"]: float(f["value"]) for f in hit[0].figures}
    assert (
        shares["p"] == 100.0 and shares["q"] == 25.0
    )  # all 50 West rows are empty; 50 of 200 overall


def test_evenly_spread_gaps_are_not_reported():
    assert not [f for f in _findings(_gap_table(False)) if "not spread evenly" in f.text]


def test_no_template_holds_its_own_digits():
    for csv in (_outlier_table(), _gap_table(True)):
        for f in _findings(csv):
            assert figs.template_digits(f.template) == []
