"""A model score that is too good to be true is flagged, and the column that gives it away is named."""

from __future__ import annotations

import random

import pytest

pytest.importorskip("sklearn")

from sie.datasets import Limits, LoadOptions, open_dataset, profile  # noqa: E402
from sie.workspace import modeling as md  # noqa: E402


def _run(csv: str, target: str):
    ds = open_dataset(csv.encode(), "t.csv", LoadOptions(), Limits())
    return md.run_model(ds, profile(ds), md.ModelSpec(target, 7))[0]


def _table(noise: float) -> str:
    rnd = random.Random(3)
    rows = ["id,region,amount,age,target_high"]
    for i in range(400):
        amt = rnd.randint(50, 500)
        high = amt > 250
        if rnd.random() < noise:
            high = not high
        rows.append(
            f"{i},{rnd.choice('NSEW')},{amt},{rnd.randint(20, 60)},{'yes' if high else 'no'}"
        )
    return "\n".join(rows) + "\n"


def test_a_target_made_from_a_column_is_flagged_and_the_column_is_named():
    rep = _run(_table(0.0), "target_high")
    text = " ".join(rep.warnings)
    assert "almost perfect" in text and "amount" in text
    assert "age" not in text.split("give the answer away:")[1]


def test_a_noisy_but_real_relationship_is_not_flagged():
    rep = _run(_table(0.25), "target_high")
    assert not [w for w in rep.warnings if "almost perfect" in w]


def test_a_numeric_target_that_is_a_multiple_of_a_column_is_flagged():
    rnd = random.Random(5)
    rows = ["id,region,price,cost"]
    for i in range(300):
        p = rnd.randint(10, 200)
        rows.append(f"{i},{rnd.choice('NSEW')},{p},{p * 3}")
    rep = _run("\n".join(rows) + "\n", "cost")
    text = " ".join(rep.warnings)
    assert "almost perfect" in text or any("price" in str(e) for e in rep.excluded)
