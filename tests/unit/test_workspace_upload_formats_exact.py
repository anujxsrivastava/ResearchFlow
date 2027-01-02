"""Excel and JSON uploads, the sheet choice, and exact whole-file figures beside a sampled analysis."""

from __future__ import annotations

import io
import json
import random
import threading
from decimal import Decimal
from http.client import HTTPConnection

import openpyxl
import pytest

from sie.datasets import Limits, LoadOptions
from sie.workspace import start_session
from sie.workspace.sampling import sample_csv
from sie.workspace.session import open_stream
from sie.workspace.view import session_view


def _big(n: int = 5000, huge: int = 2_500_000) -> tuple[bytes, int]:
    r = random.Random(3)
    rows, total = ["region,revenue,note,code"], 0
    for i in range(n):
        v = r.randint(1, 900)
        total += v
        rows.append(f"{'NS'[i % 2]},{v},x{i},A{i}")
    rows.append(f"N,{huge},big,A{n}")
    return ("\n".join(rows) + "\n").encode(), total + huge


def _book() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["region", "revenue"])
    for i in range(10):
        ws.append(["NS"[i % 2], 100 + i])
    other = wb.create_sheet("Costs")
    other.append(["item", "cost"])
    for i, name in enumerate("abc"):
        other.append([name, i + 1])
    hidden = wb.create_sheet("Secret")
    hidden.append(["x"])
    hidden.append([1])
    hidden.sheet_state = "hidden"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ---- Excel and JSON -------------------------------------------------------------------------------
def test_an_excel_file_reads_its_first_visible_sheet_and_names_the_others():
    view = session_view(start_session(_book(), "book.xlsx"))
    assert view["source"]["sheets"] == ["Sales", "Costs"]  # the hidden sheet is not offered
    assert view["source"]["sheet"] == "Sales" and view["source"]["rows"] == 10
    assert "other sheets not read: 'Costs'" in view["source"]["read_as"][0]


def test_another_sheet_can_be_chosen():
    view = session_view(start_session(_book(), "book.xlsx", options=LoadOptions(sheet="Costs")))
    assert view["source"]["sheet"] == "Costs" and view["source"]["rows"] == 3
    assert [c["name"] for c in view["columns"]][:2] == ["item", "cost"]


def test_a_json_list_of_records_is_read_and_says_so():
    data = json.dumps([{"region": "N", "revenue": 5}, {"region": "S", "revenue": 7}] * 3).encode()
    s = start_session(data, "d.json")
    view = session_view(s)
    assert view["source"]["rows"] == 6 and view["source"]["read_as"][0] == "JSON records"
    assert s.ask("Total revenue").kind == "plan"


def test_the_page_accepts_excel_and_json_and_has_a_sheet_picker():
    from importlib.resources import files

    html = files("sie.web").joinpath("workspace.html").read_text(encoding="utf-8")
    assert ".xlsx,.json" in html and 'id="sheetpick"' in html and "&sheet=" in html


@pytest.fixture()
def server():
    from sie.workspace_server import make_server

    httpd = make_server(0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield httpd.server_address[1]
    httpd.shutdown()


def _post(port: int, path: str, body: bytes):
    c = HTTPConnection("127.0.0.1", port, timeout=20)
    c.request("POST", path, body=body, headers={"Content-Type": "application/octet-stream"})
    r = c.getresponse()
    return r.status, json.loads(r.read().decode())


def test_the_server_takes_an_xlsx_upload_with_a_sheet_and_refuses_an_unknown_sheet(server):
    status, view = _post(server, "/api/upload?name=book.xlsx", _book())
    assert status == 200 and view["source"]["sheet"] == "Sales"
    status, view = _post(server, "/api/upload?name=book.xlsx&sheet=Costs", _book())
    assert status == 200 and view["source"]["sheet"] == "Costs"
    status, out = _post(server, "/api/upload?name=book.xlsx&sheet=Nope", _book())
    assert status == 422 and "Nope" in out["error"]
    status, out = _post(server, "/api/upload?name=book.xlsx&sheet=Secret", _book())
    assert status == 422  # a hidden sheet cannot be chosen


# ---- exact whole-file figures ---------------------------------------------------------------------
def test_the_sampling_pass_keeps_exact_figures_of_every_all_numeric_column():
    data, total = _big()
    note = sample_csv(io.BytesIO(data), limits=Limits(max_rows=500), max_rows=300).note
    by = {c["column"]: c for c in note.columns}
    assert set(by) == {"revenue"}  # text columns and a code column get none
    assert by["revenue"]["sum"] == str(total) and by["revenue"]["count"] == 5001
    assert by["revenue"]["max"] == "2500000" and by["revenue"]["min"] == "1"


def test_sums_are_exact_decimals_not_float_sums():
    rows = "v\n" + "\n".join(["0.1"] * 1000 + ["123456789012345678901234567890.5"])
    note = sample_csv(io.BytesIO(rows.encode()), limits=Limits(max_rows=50), max_rows=20).note
    assert Decimal(note.columns[0]["sum"]) == Decimal("123456789012345678901234567990.5")


@pytest.mark.parametrize("bad", ["N/A", "1,200", "$5", "1e3", "abc"])
def test_a_column_with_anything_but_plain_numbers_gets_no_exact_figures(bad):
    rows = "v\n" + "\n".join(["1"] * 200 + [f'"{bad}"'] + ["2"] * 200)
    note = sample_csv(io.BytesIO(rows.encode()), limits=Limits(max_rows=50), max_rows=20).note
    assert note.columns == ()


def test_declared_null_markers_and_empty_cells_do_not_stop_a_column():
    rows = "v\n" + "\n".join(["1", "", "2", "NA"] * 100)
    note = sample_csv(
        io.BytesIO(rows.encode()),
        options=LoadOptions(na_values=("NA",)),
        limits=Limits(max_rows=50),
        max_rows=20,
    ).note
    assert note.columns[0]["count"] == 200 and note.columns[0]["sum"] == "300"


def _sampled():
    data, total = _big()
    return open_stream(io.BytesIO(data), "big.csv", limits=Limits(max_rows=500)), total


def test_cards_and_a_finding_show_the_whole_file_and_say_the_biggest_rows_are_missing():
    s, total = _sampled()
    view = session_view(s)
    cards = {c["label"]: c for c in view["cards"]}
    assert cards["Total revenue, whole file"]["value"] == f"{total:,}"
    assert cards["Largest revenue, whole file"]["value"] == "2,500,000"
    assert (
        cards["Total revenue, whole file"]["checked"] is False
    )  # single pass: never claimed verified
    text = " ".join(f["text"] for f in view["findings"])
    assert "largest value in the whole file is 2,500,000" in text and "not in the sample" in text


def test_no_warning_when_the_sample_holds_the_largest_value():
    rows = "revenue\n" + "\n".join(str(i % 50 + 1) for i in range(3000)) + "\n"
    s = open_stream(io.BytesIO(rows.encode()), "flat.csv", limits=Limits(max_rows=400))
    assert not any("not in the sample" in f["text"] for f in session_view(s)["findings"])


def test_a_total_on_a_sampled_file_is_answered_with_the_exact_whole_file_figure():
    s, total = _sampled()
    step = s.ask("What is the total revenue?")
    assert step.kind == "plan" and "The table above is the sample" in step.message
    assert f"sum of revenue = {total}" in step.message and "5,001 rows" in step.message
    assert "not re-counted a second way" in step.message
    assert s.ask("revenue ka ausat").kind == "plan"
    mean = Decimal(total) / Decimal(5001)
    assert f"mean of revenue = {str(round(mean, 6))[:9]}" in s.steps[-1].message


def test_a_whole_file_session_has_none_of_this():
    data, _ = _big(200, 5000)
    s = start_session(data, "small.csv")
    assert not any("whole file" in c["label"] for c in session_view(s)["cards"])
    assert "Whole file" not in s.ask("Total revenue").message
