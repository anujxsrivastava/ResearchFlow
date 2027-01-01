"""The page's interactive charts and tables: what the server sends them and how the page behaves.

The chart data must be the table's own numbers (hovering may never show a figure that is not in the
verified table); the browser tests need Playwright and Chromium (skipped without them unless
REQUIRE_BROWSER=1, which CI sets)."""

from __future__ import annotations

import os
import threading

import pytest
from test_workspace_core import SALES

from sie.workspace.session import start_session
from sie.workspace.view import session_view
from sie.workspace_server import make_server

REQUIRED = os.environ.get("REQUIRE_BROWSER") == "1"


def test_chart_data_is_read_from_the_verified_table():
    view = session_view(start_session(SALES, "sales.csv"))
    charts = [a for a in view["analyses"] if a["exportable"] and a.get("plot")]
    assert charts, "the starter analyses include bar charts"
    for a in charts:
        plot, table = a["plot"], a["table"]
        xi, yi = table["columns"].index(plot["x"]), table["columns"].index(plot["y"])
        assert plot["labels"] == [str(r[xi]) for r in table["rows"]][: len(plot["labels"])]
        assert plot["shown"] == [r[yi] for r in table["rows"]][: len(plot["shown"])]
        assert len(plot["labels"]) == len(plot["values"]) == len(plot["shown"])


def test_group_column_is_named_only_for_grouped_bars():
    view = session_view(start_session(SALES, "sales.csv"))
    by_op = {a["spec"]["op"]: a for a in view["analyses"] if a["exportable"]}
    assert by_op["value_counts"]["group_column"] in ("region", "product")
    assert by_op["describe"].get("plot") is None
    assert by_op["describe"]["group_column"] is None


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
def base():
    server = make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


WIDE = b"id,region,units,revenue,cost,margin,channel,rep,week,notes\n" + b"".join(
    f"{i},{'NSEW'[i % 4]},{i + 1},{(i + 1) * 10},{i + 3},{i % 5},web,r{i % 3},{i % 9},n\n".encode()
    for i in range(30)
)


def _loaded(browser, base, tmp_path, width=1280, data=SALES):
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.set_default_timeout(8000)
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
    page.on(
        "console", lambda m: problems.append(m.text) if m.type in ("error", "warning") else None
    )
    page.goto(base + "/")
    csv = tmp_path / "sales.csv"
    csv.write_bytes(data)
    page.set_input_files("#file", str(csv))
    page.wait_for_selector("#starter svg.ichart")
    return page, problems


def _rows_now(text: str) -> int:
    import re

    return int(
        re.search(r"([\d,.\s]+) rows", text).group(1).replace(",", "").replace(".", "").strip()
    )


def test_hover_select_sort_and_keep_only(browser, base, tmp_path):
    page, problems = _loaded(browser, base, tmp_path)
    art = page.locator("#starter article", has=page.locator("svg.ichart")).first
    bar = art.locator("g.bg").first
    label = bar.get_attribute("aria-label")
    bar.hover()
    assert art.locator(".tip:not([hidden])").inner_text() == label
    bar.click()
    assert art.locator("g.bg.sel").count() == 1
    assert art.locator("tr.sel").count() == 1  # the same value is marked in the table
    assert "Keep only" in art.locator(".pick").inner_text()
    art.locator("select").select_option("desc")
    values = [
        float(x.get_attribute("aria-label").split(": ")[1].replace(",", ""))
        for x in art.locator("g.bg").all()
    ]
    assert values == sorted(values, reverse=True)
    rows_before = _rows_now(page.inner_text("#srcinfo"))
    art.get_by_role("button", name="Keep only").click()
    page.wait_for_function(
        "n => Number(/([\\d,.\\s]+) rows/.exec(document.getElementById('srcinfo').textContent)[1].replace(/\\D/g, '')) < n",
        arg=rows_before,
    )
    assert "1 cleaning step" in page.inner_text("#srcinfo")  # one undoable cleaning step
    assert problems == []


def test_keyboard_reaches_a_bar_and_the_table_sorts_and_searches(browser, base, tmp_path):
    page, problems = _loaded(browser, base, tmp_path, data=WIDE)
    art = page.locator("#starter article", has=page.locator("svg.ichart")).first
    art.locator("g.bg").nth(1).focus()
    page.keyboard.press("Enter")
    assert art.locator("g.bg.sel").count() == 1
    summary = page.locator("#starter article").first  # the column summary has more than 8 rows
    summary.get_by_role("button", name="Sort by column").click()
    assert summary.locator("th[aria-sort=ascending]").count() == 1
    summary.get_by_role("button", name="Sort by column").click()
    assert summary.locator("th[aria-sort=descending]").count() == 1
    summary.locator(".tsearch").fill("revenue")
    assert summary.locator("tbody tr").count() == 1
    assert "1 of" in summary.inner_text()
    assert problems == []


def test_every_tab_is_reachable_without_scrolling_the_tab_bar(browser, base, tmp_path):
    page, _ = _loaded(browser, base, tmp_path)
    assert page.evaluate("(n => n.scrollWidth <= n.clientWidth)(document.getElementById('tabs'))")
    right = page.evaluate("document.getElementById('t-report').getBoundingClientRect().right")
    assert right < 1280
