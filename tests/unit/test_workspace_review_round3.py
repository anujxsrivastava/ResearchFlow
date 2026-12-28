"""Third review: a cleaning step that the independent check refused although it was right (duplicates after
a fill), a real file size that never reached the page, a headline picked by column order, and the same
refusal piling up in the history."""

from __future__ import annotations

import io
import random

import pandas as pd

from sie.datasets import Limits
from sie.workspace import build_workspace, open_stream, start_session
from sie.workspace.view import session_view

FILL = {"op": "fill_missing", "column": "age", "method": "median", "value": None}
DEDUP = {"op": "remove_duplicates", "subset": None}


def _people(whole_numbers: bool, n: int = 400) -> bytes:
    r = random.Random(5)
    rows = ["id,age,sex"]
    for i in range(n):
        age = (
            ""
            if r.random() < 0.2
            else (str(r.randint(20, 60)) if whole_numbers else f"{r.randint(20, 60)}.0")
        )
        rows.append(f"{i},{age},{r.choice('mf')}")
    return ("\n".join(rows) + "\n").encode()


def _dedupe_after_fill(data: bytes):
    s = start_session(data, "p.csv")
    assert s.clean({"op": "drop_column", "column": "id"}).kind == "clean"
    assert s.clean(FILL).kind == "clean"
    return s, s.clean(DEDUP)


def test_duplicates_can_be_removed_after_filling_a_column_written_as_whole_numbers():
    s, step = _dedupe_after_fill(_people(True))
    assert step.kind == "clean", step.message
    assert s.workspace.cleaning_verification.status == "verified"


def test_duplicates_can_be_removed_after_filling_a_column_written_with_decimals():
    s, step = _dedupe_after_fill(_people(False))
    assert step.kind == "clean", step.message
    assert s.workspace.cleaning_verification.status == "verified"


def test_dedupe_after_fill_removes_the_rows_pandas_finds():
    s, step = _dedupe_after_fill(_people(True))
    frame = s.workspace.dataset.frame
    assert not frame.astype(str).duplicated().any()
    assert len(frame) == len(s.workspace.dataset.frame.drop_duplicates())


def test_the_same_refusal_twice_in_a_row_is_one_note_in_the_history():
    s = start_session(_people(True), "p.csv")
    s.clean({"op": "flag_outliers", "column": "age", "k": 1.5})
    first = s.clean({"op": "flag_outliers", "column": "age", "k": 1.5})
    again = s.clean({"op": "flag_outliers", "column": "age", "k": 1.5})
    assert first.kind == "clean_rejected" and again.index == first.index
    assert [x.kind for x in s.steps].count("clean_rejected") == 1


def test_a_different_step_in_between_keeps_both_refusals():
    s = start_session(_people(True), "p.csv")
    s.clean({"op": "flag_outliers", "column": "age", "k": 1.5})
    s.clean({"op": "flag_outliers", "column": "age", "k": 1.5})
    s.clean({"op": "drop_column", "column": "sex"})
    s.clean({"op": "flag_outliers", "column": "age", "k": 1.5})
    assert [x.kind for x in s.steps].count("clean_rejected") == 2


def _big(n: int = 8000) -> bytes:
    r = random.Random(1)
    rows = ["grp,amt"] + [f"{r.choice('abc')},{r.randint(1, 99)}" for _ in range(n)]
    return ("\n".join(rows) + "\n").encode()


def test_the_real_row_count_of_a_sampled_file_is_on_the_page_and_says_it_was_counted_once():
    s = open_stream(io.BytesIO(_big()), "big.csv", limits=Limits(max_bytes=20_000))
    cards = {c["id"]: c for c in session_view(s)["cards"]}
    assert cards["card_rows_in_file"]["value"] == "8,000"
    assert "not re-counted" in cards["card_rows_in_file"]["detail"]
    assert cards["card_rows_in_file"]["checked"] is False
    assert cards["card_rows"]["checked"] is True


def test_a_whole_file_has_no_whole_file_card_and_every_card_is_checked():
    s = start_session(_people(True), "p.csv")
    cards = session_view(s)["cards"]
    assert all(c["checked"] for c in cards) and "card_rows_in_file" not in {c["id"] for c in cards}


def test_headline_prefers_amount_over_unit_price_whatever_the_column_order():
    df = pd.DataFrame(
        {
            "unit_price": [1.5, 2.5, 3.5],
            "qty": [1, 2, 3],
            "amount": [1.5, 5.0, 10.5],
            "g": list("abc"),
        }
    )
    ws = build_workspace(df.to_csv(index=False).encode(), "s.csv")
    assert any(c.label == "Mean of amount" for c in ws.cards)


def test_fare_counts_as_money_so_it_is_the_headline_rather_than_a_yes_no_column():
    df = pd.DataFrame(
        {
            "Survived": [0, 1, 1, 0],
            "Pclass": [3, 1, 2, 3],
            "Fare": [7.25, 71.3, 8.05, 53.1],
            "Sex": list("mfmf"),
        }
    )
    ws = build_workspace(df.to_csv(index=False).encode(), "t.csv")
    assert any(c.label == "Mean of Fare" for c in ws.cards)
