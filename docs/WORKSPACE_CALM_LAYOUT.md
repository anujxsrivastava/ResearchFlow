# Workspace: calmer layout (2027-01-01)

A UI-only change to `src/sie/web/workspace.html`. No analytics, no new dependency, nothing leaves the computer.

- **One status line.** The permanent "Loaded." banner, the four stat tiles and the separate file line were replaced by one compact line: file name, rows, columns, cleaning steps, and "N of M results checked". It is the same on every tab.
- **Charts first.** On Overview the charts and tables come before the key-figure cards and findings.
- **Help text that looks like help.** The "What is this?" / "What can I ask?" lines have an info icon and the brand colour; "Newest first." sits next to the heading.
- **Tabs.** The header (with the tabs) was already sticky; on narrow screens the tab row now fades at the right edge to show it scrolls.
- **Theme button** is an icon (sun/moon) with an accessible name instead of the word "Theme".
- **Numbers** in the status line use the browser's own locale grouping (for example 1,23,456 with an Indian locale).

Not done on purpose: values inside the user's data (tables, dates in cells) are shown exactly as in the file and are never re-formatted, so a date format setting would have nothing to change in this page today.
