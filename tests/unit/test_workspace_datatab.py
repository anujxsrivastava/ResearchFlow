"""The Data tab in a real browser: sorting, search, filters, column summary, the CSV link and turning a
filter into approved cleaning steps. Needs Playwright and Chromium (CI sets REQUIRE_BROWSER=1)."""

from __future__ import annotations

from test_workspace_core import SALES
from test_workspace_interactive import _loaded, base, browser  # noqa: F401


def _col(page, k):
    return [c.inner_text() for c in page.locator(f"#dtable tbody tr td:nth-child({k})").all()]


def test_data_tab_sort_search_filter_summary_keep(browser, base, tmp_path):  # noqa: F811
    page, problems = _loaded(browser, base, tmp_path)
    page.get_by_role("tab", name="Data").click()
    page.wait_for_selector("#dtable tbody tr")
    total = page.locator("#dtable tbody tr").count()
    assert "rows in the working copy" in page.locator("#dstatus").inner_text()
    head = [h.inner_text() for h in page.locator("#dtable th button.thb").all()]
    k = head.index("units") + 2  # the first cell of each row is the row number

    page.locator("#dtable th button.thb", has_text="units").click()
    page.wait_for_function("() => document.querySelector('#dtable th[aria-sort=ascending]')")
    nums = [float(x) for x in _col(page, k) if x != "empty"]
    assert nums == sorted(nums)
    page.locator("#dtable th button.thb", has_text="units").click()
    page.wait_for_function("() => document.querySelector('#dtable th[aria-sort=descending]')")
    nums = [float(x) for x in _col(page, k) if x != "empty"]
    assert nums == sorted(nums, reverse=True)

    page.fill("#dq", "north")
    page.wait_for_function(
        "() => document.querySelector('#dstatus').textContent.indexOf(' of ') > 0"
    )
    assert page.locator("#dtable tbody tr").count() < total
    page.get_by_role("button", name="Clear search and filters").click()
    page.wait_for_function(
        "() => document.querySelector('#dstatus').textContent.indexOf('rows in') > 0"
    )

    page.select_option("#dfcol", "region")
    page.fill("#dfv1", "North")
    page.get_by_role("button", name="Add filter").click()
    page.wait_for_function(
        "() => document.querySelector('#dstatus').textContent.indexOf(' of ') > 0"
    )
    assert set(_col(page, head.index("region") + 2)) == {"North"}
    assert page.locator("#dchips button.chip").count() == 1

    page.locator("#dtable th button.info").nth(head.index("units")).click()
    page.wait_for_selector("#dsum .dbar")
    assert "Smallest" in page.locator("#dsum").inner_text()
    assert "/api/data.csv?" in page.get_attribute("#dcsv", "href")

    page.once("dialog", lambda d: d.accept())
    page.get_by_role("button", name="Keep only these rows").click()
    page.wait_for_selector("#p-clean:not([hidden])")
    page.get_by_role("tab", name="Data").click()
    page.wait_for_selector("#dtable tbody tr")
    assert set(_col(page, head.index("region") + 2)) == {"North"}
    assert page.locator("#dchips button.chip").count() == 0
    assert problems == []


def test_data_tab_refuses_bad_input_in_words(browser, base, tmp_path):  # noqa: F811
    page, problems = _loaded(browser, base, tmp_path, data=SALES)
    page.get_by_role("tab", name="Data").click()
    page.wait_for_selector("#dtable tbody tr")
    page.select_option("#dftest", "between")
    page.select_option("#dfcol", "units")
    page.fill("#dfv1", "abc")
    page.get_by_role("button", name="Add filter").click()
    page.wait_for_selector("#dmsg .msg.error")
    assert page.locator("#dchips button.chip").count() == 0
    assert problems == [] or all("422" in p for p in problems)
