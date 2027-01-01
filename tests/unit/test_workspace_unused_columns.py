"""Suggestions to remove columns that cannot help: constant, one-value-per-row and repeated columns."""

from __future__ import annotations

from sie.datasets import Limits, LoadOptions, open_dataset, profile
from sie.workspace import cleaning as cl


def _suggest(csv: str):
    ds = open_dataset(csv.encode(), "t.csv", LoadOptions(), Limits())
    return {x.id: x for x in cl.suggest(ds, profile(ds), "sha")}


def _table(rows: int = 30) -> str:
    lines = ["order_id,country,free_text,amount,amount_copy,region,patient_id"]
    for i in range(rows):
        lines.append(
            f"{1000 + i},India,note number {i} {'x' * (i % 7)},{10 + i % 9},{10 + i % 9}.0,"
            f"{'NSEW'[i % 4]},{i % 6}"
        )
    return "\n".join(lines) + "\n"


def test_constant_id_unique_text_and_copy_are_each_suggested_with_the_right_weight():
    got = _suggest(_table())
    drops = {k.split(":", 1)[1]: v for k, v in got.items() if k.startswith("drop_column:")}
    assert set(drops) == {"country", "order_id", "free_text", "amount_copy"}
    assert drops["country"].optional is False  # the same value everywhere: safe to bulk-apply
    for name in ("order_id", "free_text", "amount_copy"):
        assert drops[name].optional is True  # judgement calls: never part of "Apply all"
    assert "same country" in drops["country"].reason
    assert "repeats amount" in drops["amount_copy"].reason
    assert all(isinstance(v.step, cl.DropColumn) for v in drops.values())


def test_useful_columns_are_left_alone():
    got = _suggest(_table())
    for name in ("amount", "region", "patient_id"):  # patient_id repeats: it groups rows
        assert f"drop_column:{name}" not in got


def test_a_small_table_never_gets_the_one_value_per_row_suggestion():
    got = _suggest(_table(rows=8))
    assert "drop_column:order_id" not in got and "drop_column:free_text" not in got
    assert "drop_column:country" in got  # constant is still constant


def test_mostly_empty_column_keeps_its_single_existing_suggestion():
    rows = ["a,b"] + [f"{i}," + ("" if i % 5 else "x") for i in range(30)]
    got = [k for k in _suggest("\n".join(rows) + "\n") if k == "drop_column:b"]
    assert got == ["drop_column:b"]


def test_every_suggestion_dict_says_whether_it_is_optional():
    got = _suggest(_table())
    assert all("optional" in x.to_dict() for x in got.values())


def test_flag_outliers_is_never_part_of_apply_all_and_the_finding_reads_well():
    rows = ["id,amount"] + [f"{i},{100 + i % 50}" for i in range(60)] + ["99,99999"]
    got = _suggest("\n".join(rows) + "\n")
    flag = got["flag_outliers:amount"]
    assert flag.optional is True
    from sie.workspace.session import start_session

    ws = start_session(("\n".join(rows) + "\n").encode(), "t.csv").workspace
    text = " ".join(f.text for f in ws.findings)
    assert "do barely" not in text
