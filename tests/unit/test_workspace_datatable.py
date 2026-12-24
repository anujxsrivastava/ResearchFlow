"""The Data tab's engine: sort, search, filter and column summaries, each compared with plain pandas
computed independently from the same CSV text."""

from __future__ import annotations

import io

import pandas as pd
import pytest

from sie.workspace import datatable as dt
from sie.workspace.session import start_session

CSV = (
    b"id,region,units,price,when,note\n"
    b"1,North,5,10.5,2025-01-03,a\n"
    b"2,south,12,3.0,2025-02-10,\n"
    b"3,North,,7.25,2025-02-11,big deal\n"
    b"4,East,100,1.0,2025-03-01,b\n"
    b"5,South,7,,2025-03-09,c\n"
    b"6,North,30,9.0,2025-04-02,Deal\n"
)
REF = pd.read_csv(io.BytesIO(CSV), dtype=str, keep_default_na=False)


@pytest.fixture
def ws():
    return start_session(CSV, "t.csv").workspace


def ids(result):
    return result["row_ids"]


def test_numbers_sort_as_numbers_and_empty_cells_go_last_either_way(ws):
    asc = dt.page(ws, sort="units")
    desc = dt.page(ws, sort="units", descending=True)
    expected = REF[REF.units != ""].assign(u=lambda d: d.units.astype(float)).sort_values("u")
    assert ids(asc)[:5] == [
        int(i) for i in expected.id
    ]  # 5, 7, 12, 30, 100 (not "100" before "12")
    assert ids(asc)[-1] == 3 and ids(desc)[-1] == 3  # the empty cell is last in both directions
    assert ids(desc)[:5] == [int(i) for i in expected.id][::-1]


def test_text_sort_ignores_capitals_and_ties_keep_file_order(ws):
    got = ids(dt.page(ws, sort="region"))
    assert got == [
        4,
        1,
        3,
        6,
        2,
        5,
    ]  # East, then North x3 in file order, then south/South in file order


def test_filters_in_not_in_between_contains_missing_present(ws):
    assert ids(dt.page(ws, filters=[{"column": "region", "test": "in", "values": ["North"]}])) == [
        1,
        3,
        6,
    ]
    assert ids(
        dt.page(ws, filters=[{"column": "region", "test": "not_in", "values": ["North", "East"]}])
    ) == [2, 5]
    # capitals matter for in/not_in (like the typed filters): "south" is not "South"
    assert ids(dt.page(ws, filters=[{"column": "region", "test": "in", "values": ["South"]}])) == [
        5
    ]
    assert ids(
        dt.page(ws, filters=[{"column": "units", "test": "between", "low": "7", "high": "30"}])
    ) == [2, 5, 6]
    assert ids(dt.page(ws, filters=[{"column": "price", "test": "between", "high": "3"}])) == [2, 4]
    assert ids(
        dt.page(
            ws,
            filters=[
                {"column": "when", "test": "between", "low": "2025-02-11", "high": "2025-03-09"}
            ],
        )
    ) == [3, 4, 5]
    assert ids(dt.page(ws, filters=[{"column": "note", "test": "contains", "value": "DEAL"}])) == [
        3,
        6,
    ]
    assert ids(dt.page(ws, filters=[{"column": "units", "test": "missing"}])) == [3]
    assert ids(dt.page(ws, filters=[{"column": "note", "test": "present"}])) == [1, 3, 4, 5, 6]


def test_filters_combine_with_and_and_with_search_and_paging(ws):
    both = [
        {"column": "region", "test": "in", "values": ["North"]},
        {"column": "units", "test": "between", "low": "6"},
    ]
    assert ids(dt.page(ws, filters=both)) == [6]
    assert dt.page(ws, query="deal")["matching"] == 2
    p = dt.page(ws, sort="id", limit=2, offset=2)
    assert ids(p) == [3, 4] and p["matching"] == 6 and p["total"] == 6


def test_cells_are_shown_as_in_the_file_and_empty_as_empty(ws):
    p = dt.page(ws, sort="id", limit=3)
    assert p["rows"][0] == ["1", "North", "5", "10.5", "2025-01-03", "a"]
    assert p["rows"][2][2] == "" and p["rows"][1][5] == ""


@pytest.mark.parametrize(
    "bad",
    [
        [{"column": "nope", "test": "in", "values": ["x"]}],
        [{"column": "region", "test": "regex", "value": "x"}],
        [{"column": "region", "test": "in"}],
        [{"column": "region", "test": "between", "low": "a"}],
        [{"column": "units", "test": "between"}],
        [{"column": "units", "test": "between", "low": "abc"}],
        [{"column": "when", "test": "between", "low": "last week"}],
        "not a list",
        [{"column": "region", "test": "in", "values": ["x"]}] * 13,
    ],
)
def test_bad_filters_are_refused_in_words(ws, bad):
    with pytest.raises(dt.DataViewError):
        dt.page(ws, filters=bad)


def test_bad_page_requests_are_refused(ws):
    for kw in ({"limit": 0}, {"limit": 201}, {"offset": -1}, {"sort": "nope"}):
        with pytest.raises(dt.DataViewError):
            dt.page(ws, **kw)


def test_numeric_summary_matches_pandas(ws):
    s = dt.column_summary(ws, "units")
    nums = pd.to_numeric(REF.units, errors="coerce").dropna()
    assert (
        s["missing"] == 1
        and s["numbers"]["min"] == nums.min()
        and s["numbers"]["max"] == nums.max()
    )
    assert s["numbers"]["median"] == nums.median() and s["numbers"]["mean"] == pytest.approx(
        nums.mean()
    )
    assert sum(b["count"] for b in s["bins"]) == len(nums)


def test_text_and_date_summaries(ws):
    r = dt.column_summary(ws, "region")
    assert r["top"][0] == {"value": "North", "count": 3} and r["distinct"] == 4
    d = dt.column_summary(ws, "when")
    assert d["dates"]["min"].startswith("2025-01-03") and sum(m["count"] for m in d["months"]) == 6
    with pytest.raises(dt.DataViewError):
        dt.column_summary(ws, "nope")


def test_export_holds_every_matching_row_in_view_order(ws):
    frame = dt.export_frame(
        ws,
        sort="units",
        descending=True,
        filters=[{"column": "region", "test": "in", "values": ["North"]}],
    )
    assert list(frame["id"]) == ["6", "1", "3"]


def test_the_view_does_not_change_the_data(ws):
    before = ws.dataset.frame.copy()
    dt.page(ws, sort="units", query="a", filters=[{"column": "units", "test": "missing"}])
    pd.testing.assert_frame_equal(before, ws.dataset.frame)
