"""The starter analyses pick the columns that matter, not the first columns in the file."""

from __future__ import annotations

import random

from sie.workspace.session import start_session


def _wide(n_fill: int = 38) -> str:
    rnd = random.Random(4)
    fill = [f"m{i}" for i in range(n_fill)]
    rows = ["order_id,region,qty,amount," + ",".join(fill) + ",late_a,late_b"]
    for i in range(300):
        a = rnd.random()
        vals = [f"{rnd.random():.3f}" for _ in fill]
        rows.append(
            ",".join(
                [str(i), rnd.choice("NSEW"), str(rnd.randint(1, 9)), str(rnd.randint(50, 900))]
            )
            + ","
            + ",".join(vals)
            + f",{a:.4f},{a * 2 + rnd.random() * 0.001:.4f}"
        )
    return "\n".join(rows) + "\n"


def _ws(csv: str):
    return start_session(csv.encode(), "w.csv").workspace


def test_a_strong_pair_in_the_last_columns_is_not_missed():
    ws = _ws(_wide())
    corr = next(i for i in ws.items if i.planned.spec.op == "correlation")
    assert {"late_a", "late_b"} <= set(corr.planned.spec.columns)
    assert len(corr.planned.spec.columns) == 6
    assert corr.verification.status == "verified"
    top = corr.result.table.assign(r=lambda t: t["coefficient"].abs()).sort_values("r").iloc[-1]
    assert {top["a"], top["b"]} == {"late_a", "late_b"} and top["r"] > 0.99


def test_money_columns_come_before_counts_in_the_plan_and_the_headline():
    ws = _ws(_wide())
    titles = [i.planned.title for i in ws.items]
    assert "Sum of amount by region" in titles  # not "Sum of qty by region", though qty comes first
    labels = [c.label for c in ws.cards]
    assert "Mean of amount" in labels and "Mean of qty" not in labels


def test_when_no_name_says_money_the_file_order_is_kept():
    csv = "a,b,g\n" + "\n".join(f"{i % 7},{i % 5 + 100},{'xy'[i % 2]}" for i in range(60)) + "\n"
    ws = _ws(csv)
    assert "Mean of a" in [c.label for c in ws.cards]


def test_a_narrow_file_uses_all_its_numeric_columns_for_correlation():
    csv = (
        "x,y,z,g\n"
        + "\n".join(f"{i % 13},{i * 2 % 11},{i % 3},{'ab'[i % 2]}" for i in range(50))
        + "\n"
    )
    corr = next(i for i in _ws(csv).items if i.planned.spec.op == "correlation")
    assert list(corr.planned.spec.columns) == ["x", "y", "z"]
