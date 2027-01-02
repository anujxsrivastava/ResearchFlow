"""Column roles: a revenue column is not an identifier, a code is not a copy of a quantity, unlike
currencies are not quietly added, and a price is averaged rather than summed."""

from __future__ import annotations

import random

from sie.workspace import start_session


def _sales(n: int = 12) -> bytes:
    rows = ["region,product,revenue"]
    for i in range(n):
        rows.append(f"{'North' if i < n // 2 else 'South'},P{i % 3},{100 + i * 10 + (i * 7) % 13}")
    return ("\n".join(rows) + "\n").encode()


def titles(s) -> list[str]:
    return [i.planned.title for i in s.workspace.items]


def test_a_revenue_column_with_all_different_whole_numbers_is_still_summed():
    s = start_session(_sales(), "t.csv")
    assert "Sum of revenue by region" in titles(s)
    item = next(i for i in s.workspace.items if i.planned.title == "Sum of revenue by region")
    assert item.verification.status == "verified"
    got = {r["region"]: r["revenue:sum"] for r in item.result.table.to_dict("records")}
    want = {"North": 0, "South": 0}
    for i in range(12):
        want["North" if i < 6 else "South"] += 100 + i * 10 + (i * 7) % 13
    assert got == want


def test_a_plain_row_counter_or_an_id_named_column_is_still_an_identifier():
    csv = "region,row_no,ticket,revenue\n" + "\n".join(
        f"{'N' if i % 2 else 'S'},{i},{1000 + i * 3},{5 + (i * 7) % 11}" for i in range(1, 16)
    )
    s = start_session(csv.encode(), "t.csv")
    assert not any("row_no" in t for t in titles(s))
    assert not any("ticket" in t for t in titles(s))  # a code, not money or a count
    assert any("revenue" in t for t in titles(s))


def test_a_sku_code_is_not_reported_as_a_copy_of_quantity():
    for n in (2, 12, 30):
        csv = "sku,quantity\n" + "\n".join(f"{i:03d},{i}" for i in range(1, n + 1))
        s = start_session(csv.encode(), "t.csv")
        assert not any("repeats" in x.reason for x in s.suggestions()), n


def test_real_copies_are_still_found():
    csv = "a,b,c\n" + "\n".join(f"{i},{i},{i % 3}" for i in range(1, 31))
    s = start_session(csv.encode(), "t.csv")
    assert any("b repeats a" in x.reason for x in s.suggestions())


def test_a_code_and_a_number_with_the_same_digits_in_differently_named_columns_are_not_copies():
    csv = "sku,quantity\n" + "\n".join(f"{i},{i}" for i in range(1, 31))
    s = start_session(csv.encode(), "t.csv")
    assert not any("repeats" in x.reason for x in s.suggestions())


def test_mixed_currency_signs_are_warned_about_and_left_out_of_apply_all():
    csv = "region,revenue\nA,$10\nA,€10\nB,$20\nB,€20\n"
    s = start_session(csv.encode(), "t.csv")
    sg = next(x for x in s.suggestions() if x.id == "text_to_number:revenue")
    assert "mixes $, €" in sg.reason and "Nothing is converted between currencies" in sg.reason
    assert sg.optional is True
    step = s.clean(sg.step)
    log = s.workspace.cleaning_steps[-1]["text"]
    assert "mixed $, €" in log and "no conversion between currencies" in log, step.message


def test_a_single_currency_column_is_not_warned_about():
    csv = "region,revenue\nA,$10\nA,$10.50\nB,$20\nB,$20\n"
    s = start_session(csv.encode(), "t.csv")
    sg = next(x for x in s.suggestions() if x.id == "text_to_number:revenue")
    assert "Careful" not in sg.reason and sg.optional is False


def test_a_unit_price_is_averaged_by_group_not_summed():
    r = random.Random(2)
    csv = "department,unit_price\n" + "\n".join(
        f"{r.choice('AB')},{round(r.random() * 50 + 5, 2)}" for _ in range(40)
    )
    s = start_session(csv.encode(), "t.csv")
    assert "Average of unit_price by department" in titles(s)
    item = next(i for i in s.workspace.items if "unit_price" in i.planned.title)
    assert item.verification.status == "verified"
    assert ":mean" in item.planned.y


def test_totals_and_quantities_are_still_summed():
    csv = "region,total_price,qty\n" + "\n".join(
        f"{'AB'[i % 2]},{i * 7 + 3},{i % 5 + 1}" for i in range(20)
    )
    s = start_session(csv.encode(), "t.csv")
    assert "Sum of total_price by region" in titles(s)
