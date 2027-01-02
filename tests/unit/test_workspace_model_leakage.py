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


# ---- which columns may be used is decided on the training rows only ------------------------------------
def _split(n: int, labels: list[str], seed: int = 7):
    from sklearn.model_selection import train_test_split

    y = ["class_" + v for v in labels]
    train, test = train_test_split(range(n), test_size=md.TEST_SIZE, random_state=seed, stratify=y)
    return set(train), set(test)


def _csv(n: int, labels: list[str], shadow: list[str]) -> str:
    rnd = random.Random(5)
    rows = ["region,age,shadow,outcome"]
    for i in range(n):
        rows.append(f"{rnd.choice('NSEW')},{rnd.randint(20, 60)},{shadow[i]},{labels[i]}")
    return "\n".join(rows) + "\n"


def _labels(n: int = 300) -> list[str]:
    rnd = random.Random(9)
    return [rnd.choice(["yes", "no"]) for _ in range(n)]


def test_the_copy_and_determines_checks_only_ever_see_the_training_rows(monkeypatch):
    seen: list[int] = []
    real_copy, real_det = md._same_as_target, md._determines_target
    monkeypatch.setattr(
        md, "_same_as_target", lambda s, y: (seen.append(len(s)), real_copy(s, y))[1]
    )
    monkeypatch.setattr(
        md, "_determines_target", lambda s, y, t, p: (seen.append(len(s)), real_det(s, y, t, p))[1]
    )
    labels = _labels()
    rep = _run(_csv(300, labels, ["n"] * 300), "outcome")
    assert (
        seen and set(seen) == {rep.evaluation["train_rows"]} and rep.evaluation["train_rows"] < 300
    )
    assert "training rows only" in rep.evaluation["target_checks"]


def test_a_column_that_copies_the_target_on_the_training_rows_is_left_out():
    labels = _labels()
    train, test = _split(300, labels)
    rnd = random.Random(1)
    shadow = [labels[i] if i in train else rnd.choice(["yes", "no"]) for i in range(300)]
    rep = _run(_csv(300, labels, shadow), "outcome")
    assert any(
        e["column"] == "shadow" and "copy of the target" in e["reason"] for e in rep.excluded
    )


def test_what_the_held_out_rows_say_cannot_remove_a_column():
    labels = _labels()
    train, test = _split(300, labels)
    rnd = random.Random(2)
    shadow = [labels[i] if i in test else rnd.choice(["yes", "no"]) for i in range(300)]
    rep = _run(_csv(300, labels, shadow), "outcome")
    assert not any(e["column"] == "shadow" for e in rep.excluded)  # the test rows had no say


def test_a_plain_copy_is_still_left_out_and_the_order_of_reasons_is_stable():
    labels = _labels()
    rep = _run(_csv(300, labels, labels), "outcome")
    assert [e["column"] for e in rep.excluded] == ["shadow"]
    assert "copy of the target" in rep.excluded[0]["reason"]
    assert "shadow" not in [f["column"] for f in rep.features]


def test_small_data_in_cross_validation_says_the_check_used_every_row():
    labels = _labels(40)
    rep = _run(_csv(40, labels, labels), "outcome")
    assert rep.evaluation["method"] == "cross_validation"
    assert "all rows" in rep.evaluation["target_checks"]
    assert any(e["column"] == "shadow" for e in rep.excluded)
