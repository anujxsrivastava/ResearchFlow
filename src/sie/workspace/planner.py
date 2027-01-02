"""Natural-language request -> validated analysis plan, by a small fixed grammar (no model, no network).

The planner only *proposes*: an ``OperationSpec`` (data, never code) plus how to show its table. It never
calculates anything; ``sie.datasets`` does, afterwards. Three outcomes, and nothing else:

* ``Plan``                  a typed spec, a chart kind, and a plain-language statement of how the request
                            and the column names were read (shown to the user);
* ``NeedsClarification``    the request fits the grammar but one thing cannot be decided without guessing
                            (two columns differ only by case, several date columns, no N, no grouping);
* ``Unsupported``           outside the grammar, or it names a column that does not exist or whose type
                            does not fit; the message says why and lists the real column names.

Grammar (case-insensitive keywords; whitespace collapsed; one trailing ``.``, ``!`` or ``?`` ignored)::

    compare|sum|total  [of] M by G        sum of M for each G                  (compare = sum, stated)
    average|avg|mean   [of] M by G        mean
    median | min[imum] | max[imum] [of] M by G
    trend of M by U                       sum of M per time unit (day, month, quarter, year)
    top N G by M                          the N groups with the largest sum of M
    <verb> M by G1 and G2 [and G3]        one group for each combination (table)
    show|display|plot|view|change [it|this] as|to [a] bar|line|table [chart]    re-draw the current result

``M`` and ``G`` are column names. A name is matched exactly; failing that, ignoring upper/lower case (the
note says so). Two columns that differ only by case never get silently chosen. Names with spaces may be
written in double quotes. ``by month`` etc. means the dataset's date column when ``month`` is not itself a
column name. Text is data: it is looked up among the column names and nothing else; SQL, Python, HTML or
formula text in a request cannot run, because nothing here evaluates text.

Out of scope on purpose: filters, joins, more than three group columns, arbitrary expressions, any model.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from sie.datasets.models import (
    AGG_FUNCTIONS,
    Correlation,
    GroupAggregate,
    Overall,
    ProfileResult,
    Share,
    TimeTrend,
    TopN,
    ValueCounts,
)
from sie.workspace.autoplan import ranked_numeric, summary_function
from sie.workspace.models import ChartKind

MAX_REQUEST_CHARS = 300
MAX_TOP_N = 1000
SHOWN_CHARS = 60
TIME_UNITS = {
    "day": "day", "daily": "day", "month": "month", "monthly": "month",
    "quarter": "quarter", "quarterly": "quarter", "year": "year", "yearly": "year",
    "annual": "year", "annually": "year",
}  # fmt: skip
UNSUPPORTED_UNITS = {
    "week": "week",
    "weekly": "week",
    "hour": "hour",
    "hourly": "hour",
    "minute": "minute",
}
NUMERIC_TYPES = ("integer", "decimal")
GROUP_TYPES = ("text", "boolean", "integer")
DATE_TYPES = ("date", "datetime")
# the fixed meaning of each verb (a documented rule, shown in every interpretation note)
VERBS: dict[str, str] = {
    "compare": "sum", "sum": "sum", "total": "sum", "average": "mean", "avg": "mean", "mean": "mean",
    "median": "median", "min": "min", "minimum": "min", "max": "max", "maximum": "max",
}  # fmt: skip
assert set(VERBS.values()) <= set(AGG_FUNCTIONS)
FUNCTION_WORDS = {
    "sum": "sum",
    "mean": "mean",
    "median": "median",
    "min": "minimum",
    "max": "maximum",
}

_VERB = "|".join(sorted(VERBS, key=len, reverse=True))
_AGG = re.compile(rf"^(?P<verb>{_VERB})(?:\s+of)?\s+(?P<rest>.+)$", re.I)
_TREND = re.compile(r"^trend\s+of\s+(?P<rest>.+)$", re.I)
_TOP = re.compile(r"^top\s+(?P<rest>.+)$", re.I)
_CHART = re.compile(
    r"^(?:show|display|plot|view|change|switch)(?:\s+(?:it|this|that|the\s+chart|the\s+result))?"
    r"\s+(?:as|to)\s+(?:an?\s+)?(?P<kind>bar|line|table)(?:\s+chart)?$",
    re.I,
)
_COUNT = re.compile(r"^(?:count|number|how\s+many)(?:\s+of)?(?:\s+rows)?\s+by\s+(?P<col>.+)$", re.I)
_RATE = re.compile(
    r"^(?:(?:rate|share|percent|percentage|proportion)\s+of\s+(?P<m1>.+?)"
    r"|(?P<m2>.+?)\s+(?:rate|share))\s+by\s+(?P<group>.+)$",
    re.I,
)
_LEAD = re.compile(
    r"^(?:what(?:'s|\s+is|\s+was|\s+are|\s+were)|show(?:\s+me)?|give\s+me|tell\s+me|calculate|find|get)"
    r"\s+(?:the\s+)?",
    re.I,
)
_HOW_MUCH = re.compile(
    r"^how\s+much\s+(?:is\s+(?:the\s+)?)?(?P<col>.+?)(?:\s+(?:is\s+there|in\s+total|overall|altogether))?$",
    re.I,
)
_KITNA = re.compile(
    r"^(?:kul\s+)?(?P<col>.+?)\s+(?:kitna|kitni|kitne)(?:\s+(?:hai|hua|hui|hain|tha|thi))?$", re.I
)
_KA = re.compile(
    r"^(?P<col>.+?)\s+ka\s+(?P<verb>total|sum|average|avg|mean|median|minimum|maximum|ausat|kul|yog|jod)$",
    re.I,
)
_KUL = re.compile(r"^kul\s+(?P<col>.+)$", re.I)
_HINDI_VERB = {"ausat": "average", "kul": "total", "yog": "total", "jod": "total"}
_SHARE_FROM = re.compile(
    r"^(?:what\s+)?(?:percent(?:age)?|share|proportion|%)\s+of\s+(?:the\s+)?(?P<m>.+?)\s+"
    r"(?:comes?\s+from|came\s+from|is\s+from|was\s+from|from|for)\s+(?P<v>.+)$",
    re.I,
)
_CORRELATION = re.compile(
    r"^(?:(?:the\s+)?(?:strongest|biggest|highest|main|top)\s+)?(?:correlations?|relationships?)"
    r"(?:\s+between\s+(?P<cols>.+?))?(?:\s+(?:in|of)\s+(?:the\s+)?(?:data|dataset|columns|numbers))?$",
    re.I,
)
_USING = re.compile(r"^(?P<unit>\S+)\s+using\s+(?P<col>.+)$", re.I)
_BY = re.compile(r"\s+by\s+", re.I)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f  ]")


def shown(text: object, limit: int = SHOWN_CHARS) -> str:
    """User or data text made safe to put in a message: printable, one line, no markup characters, cut
    short. Invisible and direction-changing characters become spaces; ``<`` and ``>`` become ``‹`` and ``›``."""
    plain = "".join(
        " " if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Cn", "Co", "Cs") else c
        for c in str(text)
    )
    plain = plain.replace("<", "‹").replace(">", "›")
    plain = " ".join(plain.split())
    return plain if len(plain) <= limit else plain[: limit - 1] + "…"


@dataclass(frozen=True)
class Plan:
    spec: Any  # a sie.datasets operation spec model
    chart: ChartKind
    x: str | None  # result column for labels / the x axis
    y: str | None  # result column for values
    title: str
    interpretation: str  # how the request was read, in words, for display
    notes: tuple[
        str, ...
    ] = ()  # visible rules applied (case-insensitive match, fixed verb meaning)
    focus: str | None = (
        None  # a group value the person asked about; its row is quoted in the answer
    )
    kind: Literal["plan"] = "plan"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "plan",
            "spec": self.spec.model_dump(mode="json"),
            "chart": self.chart,
            "x": self.x,
            "y": self.y,
            "title": self.title,
            "interpretation": self.interpretation,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class ChartChange:
    """Draw the current result differently. The numbers do not change and nothing is recomputed."""

    chart: ChartKind
    interpretation: str
    kind: Literal["chart_change"] = "chart_change"

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "chart_change", "chart": self.chart, "interpretation": self.interpretation}


@dataclass(frozen=True)
class NeedsClarification:
    question: str
    options: tuple[str, ...] = ()  # complete requests that the grammar reads unambiguously
    kind: Literal["clarification"] = "clarification"

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "clarification", "question": self.question, "options": list(self.options)}


@dataclass(frozen=True)
class Unsupported:
    reason: str
    available_columns: tuple[str, ...] = field(default_factory=tuple)
    kind: Literal["unsupported"] = "unsupported"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "unsupported",
            "reason": self.reason,
            "available_columns": list(self.available_columns),
        }


Outcome = Plan | ChartChange | NeedsClarification | Unsupported


def _quote(name: str) -> str:
    return f'"{name}"'


def _strip_quotes(phrase: str) -> str:
    phrase = phrase.strip()
    if len(phrase) >= 2 and phrase[0] == phrase[-1] == '"':
        return phrase[1:-1].strip()
    return phrase


@dataclass(frozen=True)
class _Found:
    name: str | None = None
    rule: str = ""  # "" exact, otherwise a visible note
    candidates: tuple[str, ...] = ()


def _resolve(phrase: str, names: list[str]) -> _Found:
    """A column by exact name, else by case-insensitive name. Several case-only matches: no choice made."""
    wanted = " ".join(_strip_quotes(phrase).split())
    if not wanted:
        return _Found()
    for name in names:
        if name == wanted or " ".join(name.split()) == wanted:
            return _Found(name)
    folded = [n for n in names if " ".join(n.split()).casefold() == wanted.casefold()]
    if len(folded) == 1:
        return _Found(
            folded[0],
            f"matched {_quote(shown(folded[0]))} ignoring upper/lower case (you wrote {_quote(shown(wanted))})",
        )
    if folded:
        return _Found(None, "", tuple(folded))
    loose = [n for n in names if _loose(n) == _loose(wanted)]
    if len(loose) == 1:
        return _Found(
            loose[0],
            f"matched {_quote(shown(loose[0]))} ignoring spaces, underscores and upper/lower case "
            f"(you wrote {_quote(shown(wanted))})",
        )
    return _Found(None, "", tuple(loose))


def _loose(name: str) -> str:
    """A name with case, plain spaces, underscores and hyphens ignored ("Unit Price" = unit_price). Any
    other character, invisible ones included, must match, so a look-alike name is never a match."""
    return "".join(ch for ch in name.casefold() if ch not in " _-")


def _unknown(phrase: str, names: list[str], what: str) -> Unsupported:
    return Unsupported(
        f"There is no column named {_quote(shown(_strip_quotes(phrase)))} (needed as {what}). "
        "Column names are matched exactly or ignoring upper/lower case; nothing is guessed.",
        tuple(names),
    )


def _clarify_columns(prefix: str, candidates: tuple[str, ...], build: Any) -> NeedsClarification:
    return NeedsClarification(
        f"{prefix} matches more than one column that differs only by upper/lower case. Which one?",
        tuple(build(c) for c in candidates),
    )


def _types(profile: ProfileResult) -> dict[str, str]:
    return {c.name: c.type for c in profile.column_profiles}


def _metric_problem(name: str, types: dict[str, str], function: str) -> Unsupported | None:
    if types[name] in NUMERIC_TYPES:
        return None
    return Unsupported(
        f"Column {_quote(shown(name))} is read as {types[name]}, and {FUNCTION_WORDS[function]} needs "
        "numbers. Text is never turned into numbers silently; a cleaning step (for example "
        "parse-number) would be needed first.",
        tuple(types),
    )


def _group_problem(name: str, types: dict[str, str]) -> Unsupported | None:
    if types[name] in GROUP_TYPES:
        return None
    return Unsupported(
        f"Column {_quote(shown(name))} is read as {types[name]}; grouping works on text, yes/no or "
        "whole-number columns here. For dates say a unit instead, for example 'by month'.",
        tuple(types),
    )


MAX_GROUP_COLUMNS = 3


def _several_groups(
    group_text: str, metric: str, function: str, notes: list[str], types: dict[str, str],
    names: list[str],
) -> Outcome:  # fmt: skip
    """'by region and product' (or 'region, product'): one group for each combination of the columns."""
    parts = [p for p in re.split(r"\s*(?:,|\band\b)\s*", group_text, flags=re.I) if p.strip()]
    if len(parts) < 2 or len(parts) > MAX_GROUP_COLUMNS:
        return Unsupported(
            f"Group by two or three columns at most, for example 'by region and product'. "
            f"Found {len(parts)} in {_quote(shown(group_text))}.",
            tuple(names),
        )
    chosen: list[str] = []
    for part in parts:
        col = _resolve(part, names)
        if col.name is None:
            if len(col.candidates) > 1:
                return _clarify_columns(
                    _quote(shown(_strip_quotes(part))), col.candidates,
                    lambda c, others=parts, me=part: (
                        f"{FUNCTION_WORDS[function].capitalize()} of {_quote(shown(metric))} by "
                        + " and ".join(_quote(shown(c if o is me else _strip_quotes(o))) for o in others)
                    ),
                )  # fmt: skip
            return _unknown(part, names, "the grouping")
        bad = _group_problem(col.name, types)
        if bad:
            return bad
        if col.name in chosen:
            return Unsupported(
                f"{_quote(shown(col.name))} is named twice in the grouping.", tuple(names)
            )
        chosen.append(col.name)
    label = f"{metric}:{function}"
    spec = _build(GroupAggregate, by=chosen, metrics=[label], sort=label, used_counts=True)
    if isinstance(spec, Unsupported):
        return spec
    shown_cols = " and ".join(shown(c) for c in chosen)
    return Plan(
        spec, "table", chosen[0], label,
        f"{FUNCTION_WORDS[function].capitalize()} of {shown(metric)} by {shown_cols}",
        f"{FUNCTION_WORDS[function].capitalize()} of {_quote(shown(metric))} for each combination of "
        f"{shown_cols}, largest first.",
        tuple(notes + [f"{len(chosen)} grouping columns: shown as a table"]),
    )  # fmt: skip


def _splits(rest: str) -> list[tuple[str, str]]:
    """Every way to cut ``rest`` at a ' by ', so column names that contain 'by' still resolve."""
    out = []
    for m in _BY.finditer(rest):
        before, after = rest[: m.start()].strip(), rest[m.end() :].strip()
        if before and after:
            out.append((before, after))
    return out


def _title_group(fn: str, metric: str, group: str) -> str:
    return f"{FUNCTION_WORDS[fn].capitalize()} of {shown(metric)} by {shown(group)}"


def _date_column(types: dict[str, str], unit: str, build: Any) -> tuple[str | None, Outcome | None]:
    dates = [n for n, t in types.items() if t in DATE_TYPES]
    if not dates:
        return None, Unsupported(
            f"'by {unit}' needs a date column and the data has none. Columns: "
            + ", ".join(_quote(shown(n)) for n in types),
            tuple(types),
        )
    if len(dates) > 1:
        return None, NeedsClarification(
            f"'by {unit}' could use several date columns. Which one?",
            tuple(build(d) for d in dates),
        )
    return dates[0], None


def _aggregate(verb: str, rest: str, profile: ProfileResult, *, trend: bool = False) -> Outcome:
    function = "sum" if trend else VERBS[verb.lower()]
    types = _types(profile)
    names = list(types)
    splits = _splits(rest)
    if not splits:
        verb_text = "Trend of" if trend else verb.capitalize()
        metric = _resolve(rest, names)
        if metric.name is None and len(metric.candidates) > 1:
            return _clarify_columns(
                _quote(shown(_strip_quotes(rest))),
                metric.candidates,
                lambda c: f"{verb_text} {_quote(shown(c))}",
            )
        if metric.name is None:
            return _unknown(rest, names, "the measure")
        bad = _metric_problem(metric.name, types, function)
        if bad:
            return bad
        if not trend:
            return _overall_plan(metric, function, verb.lower(), types)
        dates = [n for n in names if types[n] in DATE_TYPES]
        mq = _quote(shown(metric.name))
        if len(dates) > 1:  # name the date column in every option so none asks again
            time_options = tuple(
                f"{verb_text} {mq} by month using {_quote(shown(d))}" for d in dates[:3]
            )
        else:
            time_options = (
                tuple(f"{verb_text} {mq} by {u}" for u in ("day", "month")) if dates else ()
            )
        if trend:
            if not dates:
                return Unsupported(
                    "A trend needs a date column and the data has none. Columns: "
                    + ", ".join(_quote(shown(n)) for n in names),
                    tuple(names),
                )
            examples = time_options
        else:
            groups = [n for n in names if types[n] in GROUP_TYPES and n != metric.name]
            examples = tuple(f"{verb_text} {mq} by {_quote(shown(g))}" for g in groups[:2])
            if not examples:
                examples = time_options[:2]
        if not examples:
            return Unsupported(
                "There is no column to group by (no text, yes/no, whole-number or date column besides "
                "the measure), so there is nothing to compare.",
                tuple(names),
            )
        return NeedsClarification(
            "Which column should it be grouped by? Say 'by <column>' (or 'by month' for a date column).",
            examples,
        )
    first_failure: Outcome | None = None
    for metric_phrase, group_phrase in splits:
        outcome = _aggregate_one(verb, function, trend, metric_phrase, group_phrase, types, names)
        if not isinstance(outcome, Unsupported):
            return outcome
        first_failure = first_failure or outcome
    assert first_failure is not None
    return first_failure


def _aggregate_one(
    verb: str, function: str, trend: bool, metric_phrase: str, group_phrase: str,
    types: dict[str, str], names: list[str],
) -> Outcome:  # fmt: skip
    verb_text = "Trend of" if trend else verb.capitalize()

    def request(metric: str, group: str) -> str:
        return f"{verb_text} {_quote(shown(metric))} by {_quote(shown(group))}"

    metric = _resolve(metric_phrase, names)
    if metric.name is None and len(metric.candidates) > 1:
        return _clarify_columns(
            f"{_quote(shown(_strip_quotes(metric_phrase)))}", metric.candidates,
            lambda c: request(c, _strip_quotes(group_phrase)),
        )  # fmt: skip
    if metric.name is None:
        return _unknown(metric_phrase, names, "the measure")
    bad = _metric_problem(metric.name, types, function)
    if bad:
        return bad
    notes = [f"{verb.lower() if not trend else 'trend'} is read as {FUNCTION_WORDS[function]}"]
    if metric.rule:
        notes.append(metric.rule)

    group_text = " ".join(_strip_quotes(group_phrase).split())
    group = _resolve(group_phrase, names)
    if group.name is None and len(group.candidates) > 1:
        return _clarify_columns(
            f"{_quote(shown(group_text))}",
            group.candidates,
            lambda c: request(metric.name or "", c),
        )
    if group.name is not None:  # a real column always wins over a time-unit word
        bad = _group_problem(group.name, types)
        if bad:
            return bad
        if trend:
            return Unsupported(
                "A trend needs a time unit (day, month, quarter, year) after 'by', not a column name.",
                tuple(names),
            )
        if group.rule:
            notes.append(group.rule)
        spec = _build(GroupAggregate, by=[group.name], metrics=[f"{metric.name}:{function}"], sort=f"{metric.name}:{function}", used_counts=True)  # fmt: skip
        if isinstance(spec, Unsupported):
            return spec
        y = f"{metric.name}:{function}"
        return Plan(
            spec, "bar", group.name, y, _title_group(function, metric.name, group.name),
            f"{FUNCTION_WORDS[function].capitalize()} of {_quote(shown(metric.name))} for each "
            f"{_quote(shown(group.name))}, largest first.", tuple(notes),
        )  # fmt: skip
    using: str | None = None
    if m := _USING.match(group_text):
        group_text, using = m["unit"], m["col"]
    unit_word = group_text.casefold()
    if unit_word in UNSUPPORTED_UNITS:
        return Unsupported(
            f"'by {unit_word}' is not supported; the time units are day, month, quarter and year."
        )
    if unit_word in TIME_UNITS:
        unit = TIME_UNITS[unit_word]
        if using is not None:
            chosen = _resolve(using, names)
            if chosen.name is None and len(chosen.candidates) > 1:
                return _clarify_columns(
                    _quote(shown(_strip_quotes(using))),
                    chosen.candidates,
                    lambda c: (
                        f"{verb_text} {_quote(shown(metric.name or ''))} by {unit} using {_quote(shown(c))}"
                    ),
                )
            if chosen.name is None:
                return _unknown(using, names, "the date column")
            if types[chosen.name] not in DATE_TYPES:
                return Unsupported(
                    f"Column {_quote(shown(chosen.name))} is read as {types[chosen.name]}, not a date, "
                    f"so it cannot be used for 'by {unit}'.",
                    tuple(names),
                )
            date_col, problem = chosen.name, None
            if chosen.rule:
                notes.append(chosen.rule)
        else:
            date_col, problem = _date_column(
                types, unit, lambda d: f"{verb_text} {_quote(shown(metric.name or ''))} by {unit} using {_quote(shown(d))}"
        )  # fmt: skip
        if problem is not None:
            return problem
        assert date_col is not None
        notes.append(f"'by {unit}' uses the date column {_quote(shown(date_col))}")
        spec = _build(
            TimeTrend, date_column=date_col, metric=f"{metric.name}:{function}", freq=unit
        )
        if isinstance(spec, Unsupported):
            return spec
        y = f"{metric.name}:{function}"
        return Plan(
            spec, "line", "period", y,
            f"{FUNCTION_WORDS[function].capitalize()} of {shown(metric.name)} by {unit}",
            f"{FUNCTION_WORDS[function].capitalize()} of {_quote(shown(metric.name))} for each {unit} of "
            f"{_quote(shown(date_col))}, in time order.", tuple(notes),
        )  # fmt: skip
    if trend:
        return Unsupported(
            f"{_quote(shown(group_text))} is not a time unit; use day, month, quarter or year.",
            tuple(names),
        )
    many = " and " in group_text.casefold() or "," in group_text
    if many:
        return _several_groups(group_text, metric.name, function, notes, types, names)
    return _unknown(group_phrase, names, "the grouping")


def _build(model: Any, **fields: Any) -> Any:
    try:
        return model(**fields)
    except ValidationError as exc:
        return Unsupported(
            "The request does not form a valid operation: " + shown(exc.errors()[0]["msg"])
        )


def _top(rest: str, profile: ProfileResult) -> Outcome:
    types = _types(profile)
    names = list(types)
    distinct = {c.name: c.distinct for c in profile.column_profiles}
    blanks = {c.name: c.nulls for c in profile.column_profiles}
    parts = rest.split(None, 1)
    if len(parts) < 2:
        return Unsupported(
            "Say what to rank, for example 'Top 5 products by revenue'.", tuple(names)
        )
    first, tail = parts
    if not first.isdigit():
        if first.isascii() and first.lstrip("-").isdigit():
            return Unsupported(f"N must be a whole number from 1 to {MAX_TOP_N}.")
        return NeedsClarification(
            "How many should the top list show?",
            tuple(f"Top {n} {rest}" for n in (3, 5, 10)),
        )
    if not first.isascii():
        return Unsupported(f"N must be a whole number from 1 to {MAX_TOP_N}.")
    n = int(first)
    if not 1 <= n <= MAX_TOP_N:
        return Unsupported(
            f"N must be a whole number from 1 to {MAX_TOP_N}; you wrote {shown(first)}."
        )
    splits = _splits(tail)
    if not splits:
        return Unsupported(
            "Say what to rank by, for example 'Top 5 products by revenue'.", tuple(names)
        )
    first_failure: Outcome | None = None
    for group_phrase, metric_phrase in splits:
        outcome = _top_one(n, group_phrase, metric_phrase, types, names, distinct, blanks)
        if not isinstance(outcome, Unsupported):
            return outcome
        first_failure = first_failure or outcome
    assert first_failure is not None
    return first_failure


def _top_one(
    n: int,
    group_phrase: str,
    metric_phrase: str,
    types: dict[str, str],
    names: list[str],
    distinct: dict[str, int],
    blanks: dict[str, int],
) -> Outcome:
    def request(group: str, metric: str) -> str:
        return f"Top {n} {_quote(shown(group))} by {_quote(shown(metric))}"

    group, metric = _resolve(group_phrase, names), _resolve(metric_phrase, names)
    if group.name is None and len(group.candidates) > 1:
        return _clarify_columns(
            _quote(shown(_strip_quotes(group_phrase))), group.candidates,
            lambda c: request(c, _strip_quotes(metric_phrase)),
        )  # fmt: skip
    if metric.name is None and len(metric.candidates) > 1:
        return _clarify_columns(
            _quote(shown(_strip_quotes(metric_phrase))), metric.candidates,
            lambda c: request(_strip_quotes(group_phrase), c),
        )  # fmt: skip
    if group.name is None:
        return _unknown(group_phrase, names, "what to rank")
    if metric.name is None:
        return _unknown(metric_phrase, names, "the measure")
    bad = _group_problem(group.name, types) or _metric_problem(metric.name, types, "sum")
    if bad:
        return bad
    notes = ["'top' ranks by the sum of the measure for each group"]
    notes += [r for r in (group.rule, metric.rule) if r]
    label = f"{metric.name}:sum"
    spec = _build(TopN, by=group.name, metric=label, n=n, used_counts=True)
    if isinstance(spec, Unsupported):
        return spec
    # rows with no value form a "(null)" group of their own, so they count as a group here
    groups = distinct.get(group.name, n + 1) + (1 if blanks.get(group.name, 0) else 0)
    if blanks.get(group.name, 0):
        notes.append(
            f"{blanks[group.name]} rows have no {shown(group.name)}; they form one group, "
            "shown as (null), and are ranked with the others"
        )
    if groups <= n:  # every group fits, so a "top" list would be a misleading name
        notes.append(f"{shown(group.name)} has only {groups} groups, so all of them are listed")
        return Plan(
            spec, "bar", group.name, label,
            f"Sum of {shown(metric.name)} by {shown(group.name)}",
            f"All {groups} {_quote(shown(group.name))} groups, largest sum of "
            f"{_quote(shown(metric.name))} first (fewer groups than {n}).", tuple(notes),
        )  # fmt: skip
    return Plan(
        spec, "bar", group.name, label, f"Top {n} {shown(group.name)} by sum of {shown(metric.name)}",
        f"The {n} {_quote(shown(group.name))} groups with the largest sum of {_quote(shown(metric.name))}, "
        "largest first.", tuple(notes),
    )  # fmt: skip


def normalise(text: object) -> str | Unsupported:
    """The request text ready for the grammar, or an ``Unsupported`` for text that is not a request."""
    if not isinstance(text, str):
        return Unsupported("A request must be text.")
    if _CONTROL.search(text):
        return Unsupported("The request contains control characters; write it as plain text.")
    clean = " ".join(text.split()).rstrip(".!? ").strip()
    if not clean:
        return Unsupported("The request is empty. Try 'Sum revenue by region'.")
    if len(clean) > MAX_REQUEST_CHARS:
        return Unsupported(f"The request is longer than {MAX_REQUEST_CHARS} characters.")
    return clean


HELP = (
    "Supported requests: 'Compare <measure> by <column>', 'Sum|Average|Median|Minimum|Maximum <measure> "
    "[by <column>]', 'Trend of <measure> by month [using <date column>]', 'Top <N> <column> by "
    "<measure>', 'Count by <column>', 'Rate of <0/1 column> by <column>', 'Percentage of <measure> by "
    "<column>', 'Strongest correlations', 'Show as bar|line|table chart'. Up to three group columns: "
    "'by region and product'. Joins are not supported yet."
)


def plan_request(
    text: object,
    profile: ProfileResult,
    *,
    current: Plan | None = None,
    find_value: Callable[[str], list[str]] | None = None,
) -> Outcome:
    """Turn one request into a ``Plan`` / ``ChartChange`` / ``NeedsClarification`` / ``Unsupported``.

    ``current`` is the analysis a chart change would apply to (the last plan of the session); ``None``
    means there is nothing to re-draw yet. ``find_value`` (optional) lists the columns that hold a given
    text value, for 'what percentage of revenue comes from Pen'. Pure function of its arguments: no clock,
    no I/O of its own."""
    clean = normalise(text)
    if isinstance(clean, Unsupported):
        return clean
    if profile.rows == 0 or profile.columns == 0:
        return Unsupported("The data has no rows or no columns, so there is nothing to analyse.")
    chart = _CHART.match(clean)
    if chart:
        return _chart_change(chart["kind"].lower(), current)
    asked = clean
    clean = _LEAD.sub("", clean, count=1).strip() or clean
    if m := _CORRELATION.match(clean):
        return _correlations(m["cols"], profile)
    if m := _SHARE_FROM.match(clean):
        return _share_from(m["m"], m["v"], profile, find_value)
    if m := _HOW_MUCH.match(clean):
        return _overall_of(None, m["col"], profile, "how much")
    if m := _KITNA.match(clean):
        return _overall_of(None, m["col"], profile, "kitna")
    if m := _KA.match(clean):
        verb = m["verb"].lower()
        return _overall_of(_HINDI_VERB.get(verb, verb), m["col"], profile, f"ka {verb}")
    if (m := _KUL.match(clean)) and not _BY.search(clean):
        return _overall_of("total", m["col"], profile, "kul")
    if m := _TREND.match(clean):
        return _aggregate("trend", m["rest"], profile, trend=True)
    if m := _TOP.match(clean):
        return _top(m["rest"], profile)
    if m := _COUNT.match(clean):
        return _count(m["col"], profile)
    if m := _RATE.match(clean):
        says_share = bool(re.match(r"(?:percent|percentage|share|proportion)\b", clean, re.I)) or (
            bool(m["m2"]) and clean.lower().split(" by ")[0].endswith(" share")
        )
        return _rate(m["m1"] or m["m2"], m["group"], profile, share_ok=says_share)
    if m := _AGG.match(clean):
        return _aggregate(m["verb"], m["rest"], profile)
    if re.search(r"\boutliers?\b|\bunusual\b|\bextreme\b", clean, re.I):
        return Unsupported(
            "Finding extreme values is not a request here. Open the Data tab and click a column title "
            "to sort it (largest or smallest first), or use Clean > 'Flag outliers' / 'Remove outliers' "
            "on that column. The Findings list also names columns whose average is pulled by extremes."
        )
    if re.match(r"\s*(?:why|what\s+causes|what\s+explains)\b", clean, re.I):
        return Unsupported(
            "This tool describes what is in the data; it cannot say why. To look into a difference, "
            "compare it by another column, for example 'Average amount by region and product', or "
            "sort and filter rows in the Data tab. Findings use words like 'association', never 'cause'."
        )
    return Unsupported(f"I could not read {_quote(shown(asked))} as a request. " + HELP)


def _overall_plan(metric: _Found, function: str, said: str, types: dict[str, str]) -> Outcome:
    assert metric.name is not None
    bad = _metric_problem(metric.name, types, function)
    if bad:
        return bad
    label = f"{metric.name}:{function}"
    spec = _build(Overall, metric=label)
    if isinstance(spec, Unsupported):
        return spec
    word = FUNCTION_WORDS[function]
    notes = [f"'{said}' is read as the {word} over every row (no grouping)"]
    if metric.rule:
        notes.append(metric.rule)
    return Plan(
        spec, "table", None, None, f"{word.capitalize()} of {shown(metric.name)}",
        f"The {word} of {_quote(shown(metric.name))} over every row. Add 'by <column>' to split it.",
        tuple(notes),
    )  # fmt: skip


def _overall_of(verb: str | None, col_phrase: str, profile: ProfileResult, said: str) -> Outcome:
    """A figure for the whole column: 'What is the total revenue', 'how much revenue', 'revenue kitna hai'.
    With no verb the sum is used, or the average for a name like a unit price or an age."""
    types = _types(profile)
    names = list(types)
    col = _resolve(col_phrase, names)
    if col.name is None and len(col.candidates) > 1:
        return _clarify_columns(
            _quote(shown(_strip_quotes(col_phrase))), col.candidates,
            lambda c: f"{(verb or 'total').capitalize()} {_quote(shown(c))}",
        )  # fmt: skip
    if col.name is None:
        return _unknown(col_phrase, names, "the measure")
    function = VERBS[verb] if verb else summary_function(col.name)
    return _overall_plan(col, function, said, types)


def _correlations(cols_phrase: str | None, profile: ProfileResult) -> Outcome:
    """'What are the strongest correlations': every pair among the numeric columns (not identifiers)."""
    types = _types(profile)
    names = list(types)
    if cols_phrase:
        parts = [p for p in re.split(r"\s*(?:,|\band\b)\s*", cols_phrase.strip(), flags=re.I) if p]
        chosen: list[str] = []
        for phrase in parts:
            found = _resolve(phrase, names)
            if found.name is None and len(found.candidates) > 1:
                return _clarify_columns(
                    _quote(shown(_strip_quotes(phrase))), found.candidates,
                    lambda c, others=tuple(x for x in parts if x != phrase): (
                        f"Correlation between {_quote(shown(c))} and "
                        + ", ".join(_quote(shown(x)) for x in others)
                    ),
                )  # fmt: skip
            if found.name is None:
                return _unknown(phrase, names, "a correlation column")
            if types[found.name] not in NUMERIC_TYPES:
                return Unsupported(
                    f"Column {_quote(shown(found.name))} is read as {types[found.name]}; a correlation "
                    "needs numbers.",
                    tuple(names),
                )
            if found.name not in chosen:
                chosen.append(found.name)
        numbers, capped = chosen, False
    else:
        every = ranked_numeric(profile)
        numbers, capped = every[:8], len(every) > 8
    if len(numbers) < 2:
        return Unsupported(
            "A correlation needs at least two numeric columns (identifiers are left out). Numeric "
            "columns found: " + (", ".join(_quote(shown(n)) for n in numbers) or "none"),
            tuple(names),
        )
    spec = _build(Correlation, columns=numbers)
    if isinstance(spec, Unsupported):
        return spec
    notes = [
        "Pearson correlation of every pair; it shows how two columns move together, not that one "
        "causes the other"
    ]
    if capped:
        notes.append(
            "only the first 8 numeric columns (money names first) are used; name columns to choose"
        )
    return Plan(
        spec, "heatmap", None, None, "Correlation between numeric columns",
        "How strongly each pair of numeric columns moves together (-1 to 1; the strongest are "
        "farthest from 0).", tuple(notes),
    )  # fmt: skip


def _share_from(
    measure_phrase: str,
    value_phrase: str,
    profile: ProfileResult,
    find_value: Callable[[str], list[str]] | None,
) -> Outcome:
    """'What percentage of revenue comes from Pen': the column that holds the value Pen is found in the
    data; the answer is each value's share of the total, with Pen's in it."""
    types = _types(profile)
    names = list(types)
    value = _strip_quotes(value_phrase).strip()
    if _resolve(value, names).name is not None:  # "share of revenue from region" names a column
        return _share_by(measure_phrase, value, profile)
    holders = find_value(value) if find_value else []
    if not holders:
        return Unsupported(
            f"No text, yes/no or whole-number column holds the value {_quote(shown(value))}. Say "
            f"'Percentage of {shown(_strip_quotes(measure_phrase))} by <column>' to see every value.",
            tuple(names),
        )
    if len(holders) > 1:
        return NeedsClarification(
            f"{_quote(shown(value))} appears in more than one column. Which one?",
            tuple(
                f"Percentage of {shown(_strip_quotes(measure_phrase))} by {_quote(shown(h))}"
                for h in holders[:4]
            ),
        )
    outcome = _share_by(measure_phrase, holders[0], profile)
    if isinstance(outcome, Plan):
        return Plan(
            outcome.spec, outcome.chart, outcome.x, outcome.y, outcome.title,
            outcome.interpretation,
            (f"{_quote(shown(value))} was found in column {_quote(shown(holders[0]))}", *outcome.notes),
            focus=value,
        )  # fmt: skip
    return outcome


def _share_by(measure_phrase: str, group_phrase: str, profile: ProfileResult) -> Outcome:
    """Each group's share of the total of a measure."""
    types = _types(profile)
    names = list(types)
    metric = _resolve(measure_phrase, names)
    if metric.name is None and len(metric.candidates) > 1:
        return _clarify_columns(
            _quote(shown(_strip_quotes(measure_phrase))), metric.candidates,
            lambda c: f"Percentage of {_quote(shown(c))} by {_quote(shown(_strip_quotes(group_phrase)))}",
        )  # fmt: skip
    if metric.name is None:
        return _unknown(measure_phrase, names, "the measure")
    bad = _metric_problem(metric.name, types, "sum")
    if bad:
        return bad
    group = _resolve(group_phrase, names)
    if group.name is None and len(group.candidates) > 1:
        return _clarify_columns(
            _quote(shown(_strip_quotes(group_phrase))), group.candidates,
            lambda c: f"Percentage of {_quote(shown(metric.name or ''))} by {_quote(shown(c))}",
        )  # fmt: skip
    if group.name is None:
        return _unknown(group_phrase, names, "the grouping")
    bad = _group_problem(group.name, types)
    if bad:
        return bad
    spec = _build(Share, by=group.name, measure=metric.name)
    if isinstance(spec, Unsupported):
        return spec
    notes = ["'percentage' is read as each value's sum divided by the sum over all values"]
    notes += [r for r in (metric.rule, group.rule) if r]
    return Plan(
        spec, "bar", group.name, "share_pct",
        f"Share of {shown(metric.name)} by {shown(group.name)} (%)",
        f"Each {_quote(shown(group.name))} value's percentage of the total {_quote(shown(metric.name))}, "
        "largest first.", tuple(notes),
    )  # fmt: skip


def _count(col_phrase: str, profile: ProfileResult) -> Outcome:
    """'Count by <column>': how many rows each value has (the same table as the starter card)."""
    types = _types(profile)
    names = list(types)
    col = _resolve(col_phrase, names)
    if col.name is None and len(col.candidates) > 1:
        return _clarify_columns(
            _quote(shown(_strip_quotes(col_phrase))),
            col.candidates,
            lambda c: f"Count by {_quote(shown(c))}",
        )
    if col.name is None:
        return _unknown(col_phrase, names, "what to count by")
    bad = _group_problem(col.name, types)
    if bad:
        return bad
    spec = _build(ValueCounts, column=col.name, top=15, normalize=True)
    if isinstance(spec, Unsupported):
        return spec
    notes = ["'count' is read as the number of rows for each value"]
    if col.rule:
        notes.append(col.rule)
    return Plan(
        spec, "bar", "value", "count", f"Number of rows by {shown(col.name)}",
        f"How many rows each {_quote(shown(col.name))} value has, most common first.", tuple(notes),
    )  # fmt: skip


def _rate(
    measure_phrase: str, group_phrase: str, profile: ProfileResult, *, share_ok: bool = False
) -> Outcome:
    """'Rate of <0/1 column> by <column>': the average of a 0/1 column is the share of ones."""
    types = _types(profile)
    names = list(types)
    metric = _resolve(measure_phrase, names)
    if metric.name is None and len(metric.candidates) > 1:
        return _clarify_columns(
            _quote(shown(_strip_quotes(measure_phrase))), metric.candidates,
            lambda c: f"Rate of {_quote(shown(c))} by {_quote(shown(_strip_quotes(group_phrase)))}",
        )  # fmt: skip
    if metric.name is None:
        return Unsupported(
            f"There is no column named {_quote(shown(_strip_quotes(measure_phrase)))}. A rate or share "
            "needs a 0/1 column that is named exactly, for example 'Rate of Survived by Sex'.",
            tuple(names),
        )
    profile_by = {c.name: c for c in profile.column_profiles}
    p = profile_by[metric.name]
    if (
        share_ok
        and types[metric.name] in NUMERIC_TYPES
        and not (p.distinct == 2 and p.min == "0" and p.max == "1")
    ):
        return _share_by(
            measure_phrase, group_phrase, profile
        )  # money or a count: share of the total
    if types[metric.name] not in NUMERIC_TYPES or p.distinct != 2 or p.min != "0" or p.max != "1":
        return Unsupported(
            f"{_quote(shown(metric.name))} is not a 0/1 column, so a rate cannot be read from it. "
            "Use 'Average <measure> by <column>' for numbers.",
            tuple(names),
        )
    group = _resolve(group_phrase, names)
    if group.name is None and len(group.candidates) > 1:
        return _clarify_columns(
            _quote(shown(_strip_quotes(group_phrase))), group.candidates,
            lambda c: f"Rate of {_quote(shown(metric.name or ''))} by {_quote(shown(c))}",
        )  # fmt: skip
    if group.name is None:
        return _unknown(group_phrase, names, "the grouping")
    bad = _group_problem(group.name, types)
    if bad:
        return bad
    label = f"{metric.name}:mean"
    spec = _build(GroupAggregate, by=[group.name], metrics=[label], sort=label, used_counts=True)
    if isinstance(spec, Unsupported):
        return spec
    notes = [
        f"the average of the 0/1 column {shown(metric.name)} is the share of rows with 1 "
        "(0.25 means 25 %)"
    ]
    notes += [r for r in (metric.rule, group.rule) if r]
    return Plan(
        spec, "bar", group.name, label, f"Share of {shown(metric.name)} by {shown(group.name)}",
        f"The share of rows where {_quote(shown(metric.name))} is 1, for each {_quote(shown(group.name))}, "
        "highest first.", tuple(notes),
    )  # fmt: skip


def _chart_change(kind: str, current: Plan | None) -> Outcome:
    if current is None:
        return Unsupported(
            "There is no analysis to re-draw yet. Ask for one first, for example 'Sum revenue by region'."
        )
    want: ChartKind = kind  # type: ignore[assignment]
    if want == "line" and current.spec.op != "time_trend":
        return Unsupported(
            "A line chart is for a trend over time; this analysis is grouped by category. "
            "Use 'Show as bar chart' or 'Show as table', or ask for 'Trend of <measure> by month'."
        )
    return ChartChange(
        want, f"Same numbers, drawn as a {want}{' chart' if want != 'table' else ''}."
    )


_VERBS: tuple[tuple[str, str], ...] = (
    (r"\b(?:sum|total|overall)\b", "Sum"),
    (r"\b(?:median)\b", "Median"),
    (r"\b(?:max(?:imum)?|highest|largest|biggest|most|best)\b", "Maximum"),
    (r"\b(?:min(?:imum)?|lowest|smallest|least|worst)\b", "Minimum"),
    (r"\b(?:average|avg|mean|typical)\b", "Average"),
)


def did_you_mean(text: object, profile: ProfileResult, limit: int = 3) -> tuple[str, ...]:
    """Requests this tool does understand that are closest to a sentence it did not: built from the column
    names and verbs found in it, and kept only if the planner really accepts them."""
    if not isinstance(text, str):
        return ()
    types = _types(profile)
    low = text.lower()
    named = [
        n
        for n in sorted(types, key=lambda n: -len(n))
        if re.search(rf"(?<!\w){re.escape(n.lower())}(?:e?s)?(?!\w)", low)
    ]
    numbers = [n for n in named if types[n] in NUMERIC_TYPES]
    groups = [
        n for n in named if types[n] not in NUMERIC_TYPES and types[n] not in ("date", "datetime")
    ]
    dates = [n for n in named if types[n] in ("date", "datetime")]
    verb = next((v for pat, v in _VERBS if re.search(pat, low)), "Average")
    tries: list[str] = []
    for num in numbers[:1]:
        for grp in groups[:1]:
            tries += [f"{verb} {num} by {grp}", f"Compare {num} by {grp}", f"Top 5 {grp} by {num}"]
        if not groups:
            first = next(
                (
                    n
                    for n in types
                    if types[n] not in NUMERIC_TYPES and types[n] not in ("date", "datetime")
                ),
                None,
            )
            if first:
                tries.append(f"{verb} {num} by {first}")
        tries.append(f"Trend of {num} by month" + (f" using {dates[0]}" if dates else ""))
    for grp in groups[:1]:
        tries.append(f"Count by {grp}")
    out: list[str] = []
    for t in tries:
        if t not in out and isinstance(plan_request(t, profile), (Plan, NeedsClarification)):
            out.append(t)
    return tuple(out[:limit])
