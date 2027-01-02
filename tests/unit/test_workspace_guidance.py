"""First-time guidance on the workspace page: where to start, what to try when a request is not
understood, plain-language upload errors. Needs Playwright and Chromium (CI sets REQUIRE_BROWSER=1)."""

from __future__ import annotations

import os
import threading

import pytest
from test_workspace_core import SALES

from sie.workspace_server import make_server

REQUIRED = os.environ.get("REQUIRE_BROWSER") == "1"


@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import sync_playwright

        p = sync_playwright().start()
        try:
            b = p.chromium.launch()
        except Exception:  # noqa: BLE001
            b = p.chromium.launch(channel="chrome")
    except Exception as exc:  # noqa: BLE001
        if REQUIRED:
            pytest.fail(f"REQUIRE_BROWSER=1 but no browser is available: {exc}")
        pytest.skip(f"no Playwright/Chromium: {exc}")
    yield b
    b.close()
    p.stop()


@pytest.fixture
def page(browser, tmp_path):
    server = make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    pg = browser.new_page(viewport={"width": 1280, "height": 900})
    pg.set_default_timeout(8000)
    problems: list[str] = []
    pg.on("pageerror", lambda e: problems.append(str(e)))
    pg.on("console", lambda m: problems.append(m.text) if m.type in ("error", "warning") else None)
    pg.goto(f"http://127.0.0.1:{server.server_address[1]}/")
    pg.problems = problems  # type: ignore[attr-defined]
    pg.csv = tmp_path / "sales.csv"  # type: ignore[attr-defined]
    pg.csv.write_bytes(SALES)
    yield pg
    server.shutdown()
    server.server_close()


def _load(page):
    page.set_input_files("#file", str(page.csv))
    page.wait_for_selector("#guide")


def test_three_starting_points_lead_to_the_right_place(page):
    _load(page)
    assert page.locator("#guide button[data-go]").count() == 3
    page.click("#guide button[data-go=clean]")
    assert page.locator("#p-clean").is_visible()
    page.click("#t-overview")
    page.click("#guide button[data-go=predict]")
    assert page.locator("#p-predict").is_visible()
    page.click("#t-overview")
    page.click("#guide button[data-go=understand]")
    assert page.locator("#p-overview").is_visible()
    assert page.problems == []


def test_a_request_that_is_not_understood_offers_requests_that_work(page):
    _load(page)
    page.fill("#ask", "banana smoothie please")
    page.press("#ask", "Enter")
    page.wait_for_selector("#answer .chip")
    box = page.inner_text("#answer")
    assert (
        "Supported requests:" not in box.split("All the kinds")[0]
    )  # the syntax list is folded away
    chip = page.locator("#answer .chip").first
    text = chip.inner_text()
    chip.click()
    page.wait_for_selector("#analyses article")
    assert text in page.inner_text("#analyses")  # the suggested request really ran
    assert page.problems == []


def test_every_section_explains_itself_and_files_that_are_not_csv_are_explained(page):
    _load(page)
    for tab in ("overview", "clean", "explore", "predict", "report"):
        page.click(f"#t-{tab}")
        assert page.locator(f"#p-{tab} details.help").count() >= 1
    page.locator("#t-overview").click()
    page.evaluate(
        """() => { const dt = new DataTransfer(); dt.items.add(new File(['x'], 'sales.xls'));
        const i = document.getElementById('file'); i.files = dt.files; i.dispatchEvent(new Event('change')); }"""
    )
    page.wait_for_selector("#msg .msg.error")
    assert "Save as" in page.inner_text("#msg") and "CSV" in page.inner_text("#msg")


# a tiny export with many columns that are completely empty (like a real parts-system dump); qty is the
# same in both rows, so it is a ninth removable column
TINY = (
    "part_id,qty,name," + ",".join(f"empty{i}" for i in range(8)) + "\n"
    "A1,1,cap hub," + ",".join([""] * 8) + "\n"
    "B2,1,spark plug," + ",".join([""] * 8) + "\n"
).encode()


def test_many_suggestions_can_be_applied_and_undone_together(page):
    dialogs: list[str] = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
    page.csv.write_bytes(TINY)
    _load(page)
    page.click("#t-clean")
    page.get_by_role("button", name="Apply all").click()
    page.wait_for_function(
        "() => document.querySelector('#cleanmsg').textContent.includes('suggestions applied')"
    )
    assert len(dialogs) == 1  # one question for the whole batch, not one per column
    assert "9 of 9" in page.inner_text("#cleanmsg")
    assert page.locator("#cleanstate ol li").count() == 9
    page.get_by_role("button", name="Undo the last 9 steps together").click()
    page.wait_for_function("() => document.querySelectorAll('#cleanstate ol li').length === 0")
    assert page.problems == []


def test_a_file_too_small_to_model_says_so_before_you_press_the_button(page):
    page.csv.write_bytes(TINY)
    _load(page)
    page.click("#t-predict")
    assert "at least 20 rows" in page.inner_text("#mfew")
    assert page.locator("#mgo").is_disabled()


def test_the_ask_bar_example_uses_your_own_columns_and_unknown_columns_list_the_real_ones(page):
    _load(page)
    assert "region" in page.get_attribute("#ask", "placeholder")
    page.csv.write_bytes(TINY)
    page.click("#rm") if page.locator("#rm").count() else None
    page.set_input_files("#file", str(page.csv))
    page.wait_for_selector("#guide")
    page.fill("#ask", "top 5 product by revenue")
    page.press("#ask", "Enter")
    page.wait_for_selector("#answer .msg.error")
    assert "The columns in your file: part_id" in page.inner_text("#answer")


def test_model_cards_use_the_full_width_and_a_tab_click_clears_the_old_answer(page):
    _load(page)
    page.fill("#ask", "banana smoothie please")
    page.press("#ask", "Enter")
    page.wait_for_selector("#answer .msg.error")
    page.click("#t-predict")
    assert page.locator("#answer .msg").count() == 0  # the banner belonged to the other tab
    assert page.evaluate("getComputedStyle(document.getElementById('models')).display") == "grid"
    cols = page.evaluate("getComputedStyle(document.getElementById('models')).gridTemplateColumns")
    assert len(cols.split()) == 1  # one card per row
    page.click("#t-explore")
    assert "What can I ask?" in page.inner_text("#p-explore")


def test_predict_offers_to_keep_each_patient_together_and_uses_it(page):
    sys_path = __import__("sys").path
    sys_path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_workspace_group_split import _patients

    page.csv.write_bytes(_patients(40, 6))
    _load(page)
    page.click("#t-predict")
    assert page.locator("#mgroup").is_visible()
    assert page.locator("#mgroup").input_value() == "patient_id"  # an id that repeats is suggested
    assert "kept entirely in training or entirely in the test" in page.inner_text("#gnote")
    page.select_option("#mtarget", "outcome")
    page.click("#mgo")
    page.wait_for_selector("#models article", timeout=60000)
    assert "group holdout" in page.inner_text("#models").lower()
    assert page.problems == []


def test_an_excel_workbook_loads_and_another_sheet_can_be_picked(page, tmp_path):
    from test_workspace_upload_formats_exact import _book

    book = tmp_path / "book.xlsx"
    book.write_bytes(_book())
    page.set_input_files("#file", str(book))
    page.wait_for_selector("#guide")
    assert "Excel sheet 'Sales'" in page.inner_text("#srcinfo")
    assert page.locator("#sheetrow").is_visible()
    assert page.locator("#sheetpick option").all_inner_texts() == ["Sales", "Costs"]
    page.select_option("#sheetpick", "Costs")
    page.wait_for_function(
        "() => document.getElementById('srcinfo').textContent.indexOf(\"Excel sheet 'Costs'\") > -1"
    )
    assert "3 rows" in page.inner_text("#srcinfo")
    assert page.problems == []


def test_a_csv_shows_no_sheet_picker_and_an_old_xls_is_refused_plainly(page, tmp_path):
    _load(page)
    assert not page.locator("#sheetrow").is_visible()
    old = tmp_path / "old.xls"
    old.write_bytes(b"x")
    page.set_input_files("#file", str(old))
    page.wait_for_selector("#msg .msg.error")
    assert "CSV, Excel (.xlsx) and JSON" in page.inner_text("#msg")
