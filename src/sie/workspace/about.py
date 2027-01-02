"""Questions about the data itself ("how many columns?", "which columns can I remove?", "tell me about
region"), answered from what the tool already worked out: the profile, the findings and the cleaning
suggestions. Nothing new is calculated here and nothing is guessed, so an answer is never a number that was
not checked. What a CSV file cannot say (who owns it, what a column means) is said as exactly that."""

from __future__ import annotations

import re
from collections.abc import Callable

from sie.datasets.models import ColumnProfile, ProfileResult

from .planner import shown

_TYPE_WORDS = {
    "integer": "whole numbers",
    "float": "numbers with decimals",
    "text": "text",
    "date": "dates",
    "datetime": "dates with a time",
    "boolean": "yes/no",
    "mixed": "a mix of numbers and text",
}


def _n(value: int) -> str:
    return f"{value:,}"


def _plural(count: int, one: str, many: str | None = None) -> str:
    return f"{_n(count)} {one if count == 1 else (many or one + 's')}"


def _kind(c: ColumnProfile) -> str:
    return _TYPE_WORDS.get(c.type, c.type)


def _missing_total(profile: ProfileResult) -> int:
    return sum(c.nulls for c in profile.column_profiles)


def _columns_line(profile: ProfileResult, limit: int = 30) -> str:
    cols = profile.column_profiles
    parts = [f"{shown(c.name)} ({_kind(c)})" for c in cols[:limit]]
    more = f", and {len(cols) - limit} more" if len(cols) > limit else ""
    return "; ".join(parts) + more


def _size(profile: ProfileResult) -> str:
    return f"{_plural(profile.rows, 'row')} and {_plural(profile.columns, 'column')}"


def _column_in(text: str, profile: ProfileResult) -> ColumnProfile | None:
    """The column a question names, if it names exactly one (longest name first, whole words)."""
    low = text.lower()
    hits = [
        c
        for c in sorted(profile.column_profiles, key=lambda c: -len(c.name))
        if re.search(rf"(?<![\w]){re.escape(c.name.lower())}(?![\w])", low)
    ]
    return hits[0] if hits else None


def _describe_column(c: ColumnProfile, profile: ProfileResult) -> str:
    out = [
        f"{shown(c.name)}: {_kind(c)}; {_plural(c.non_null, 'filled value')}, "
        f"{_plural(c.nulls, 'empty cell')} ({c.null_share:.1%}); "
        f"{_plural(c.distinct, 'different value')}."
    ]
    if (
        c.min is not None
        and c.max is not None
        and c.type in ("integer", "float", "date", "datetime")
    ):
        out.append(f"Smallest {shown(c.min)}, largest {shown(c.max)}.")
    if c.name in profile.constant_columns:
        out.append("Every value is the same, so it cannot tell rows apart.")
    if c.name in profile.empty_columns:
        out.append("It is completely empty.")
    for hint in [h for h in c.hints if "--" not in h][:2]:
        out.append(shown(hint, 200))
    out.append(
        "What it means is not written in a CSV file; only you know that. "
        "Ask for example 'Average or Sum of it by another column' to look at it."
    )
    return " ".join(out)


def _overview(profile: ProfileResult, findings: list[str]) -> str:
    kinds: dict[str, int] = {}
    for c in profile.column_profiles:
        kinds[_kind(c)] = kinds.get(_kind(c), 0) + 1
    mix = ", ".join(f"{_n(k)} {name}" for name, k in sorted(kinds.items(), key=lambda kv: -kv[1]))
    miss = _missing_total(profile)
    parts = [
        f"The data has {_size(profile)} ({mix}).",
        f"{_plural(miss, 'cell')} {'is' if miss == 1 else 'are'} empty and "
        f"{_plural(profile.duplicate_rows, 'row')} repeat an earlier row.",
    ]
    if findings:
        parts.append("What stands out: " + " ".join(findings[:4]))
    parts.append(
        "What the data is about, and who owns it, is not written in a CSV file, so I can only describe what "
        "is inside it."
    )
    return " ".join(parts)


Answer = Callable[[str, ProfileResult, "Facts"], str | None]


class Facts:
    """What the session already knows, handed over as plain values so this module stays a pure function."""

    def __init__(
        self,
        *,
        file_name: str,
        size_bytes: int,
        findings: list[str],
        removable: list[str],
        cleaning_steps: int,
        checked: str,
    ) -> None:
        self.file_name = file_name
        self.size_bytes = size_bytes
        self.findings = findings
        self.removable = removable  # "Remove column X - reason" lines from the cleaning suggestions
        self.cleaning_steps = cleaning_steps
        self.checked = checked  # "7 of 7 results independently checked"


def _a_rows_cols(text: str, p: ProfileResult, f: Facts) -> str | None:
    if re.search(
        r"\bhow many (?:rows?|records?|entries|lines)\b.*\b(?:columns?|fields?)\b", text
    ) or re.search(
        r"\b(?:shape|size|dimensions?)\b.*\b(?:data|file|table|dataset)\b|\b(?:data|file|table|dataset)\b.*\b(?:shape|size|dimensions?)\b",
        text,
    ):
        return f"The data has {_size(p)}."
    if re.search(r"\bhow many (?:rows?|records?|entries|lines|observations)\b", text):
        return f"The data has {_plural(p.rows, 'row')}."
    if re.search(r"\bhow many (?:columns?|fields?|variables?|features?)\b", text):
        return f"The data has {_plural(p.columns, 'column')}."
    return None


def _a_columns(text: str, p: ProfileResult, f: Facts) -> str | None:
    if re.search(
        r"\b(?:what|which|list|show|name|give)\b.*\b(?:columns?|fields?|variables?)\b.*\b(?:have|are there|exist|in)\b|"
        r"\b(?:list|show|name)\b.*\b(?:all )?(?:the )?(?:columns?|fields?|column names)\b|\bcolumn names\b|"
        r"\bwhat (?:columns?|fields?|variables?) (?:do i have|are there|does it have)\b",
        text,
    ) and not re.search(r"\b(?:remove|drop|delete|ignore|skip|useless|unnecessary)\b", text):
        return f"{_plural(p.columns, 'column')}: {_columns_line(p)}."
    return None


def _a_missing(text: str, p: ProfileResult, f: Facts) -> str | None:
    if not re.search(
        r"\b(?:missing|blank|empty|null|nan|incomplete)\b.*\b(?:values?|cells?|data|rows?|entries|columns?)\b|"
        r"\bhow (?:much|many)\b.*\b(?:missing|blank|empty|null)\b|\bany (?:missing|blank|empty)\b",
        text,
    ):
        return None
    miss = _missing_total(p)
    if not miss:
        return "No cell is empty."
    worst = sorted((c for c in p.column_profiles if c.nulls), key=lambda c: -c.nulls)[:5]
    cells = p.rows * p.columns
    lines = ", ".join(f"{shown(c.name)} ({_n(c.nulls)}, {c.null_share:.1%})" for c in worst)
    return (
        f"{_plural(miss, 'cell')} {'is' if miss == 1 else 'are'} empty ({miss / cells:.1%} of all cells). "
        f"Most empty cells: {lines}."
    )


def _a_duplicates(text: str, p: ProfileResult, f: Facts) -> str | None:
    if not re.search(r"\b(?:duplicates?|duplicated|repeated|repeats?|repeating)\b", text):
        return None
    if not p.duplicate_rows:
        return "No row repeats an earlier row."
    return (
        f"{_plural(p.duplicate_rows, 'row')} repeat an earlier row (the first copy is not counted). "
        "Clean > 'Remove duplicate rows' removes them when you approve it."
    )


def _a_removable(text: str, p: ProfileResult, f: Facts) -> str | None:
    if not re.search(
        r"\b(?:remove|drop|delete|ignore|skip|discard|useless|unnecessary|unimportant|not needed|irrelevant|unused)\b.*\b(?:columns?|fields?|variables?)\b|"
        r"\bcolumns?\b.*\b(?:remove|drop|delete|ignore|skip|useless|unnecessary|not needed|irrelevant)\b",
        text,
    ):
        return None
    if not f.removable:
        return (
            "No column looks removable: none is empty, the same in every row, a row label or a copy of "
            "another column."
        )
    return (
        "Columns that carry little for analysis: "
        + " ".join(f.removable[:8])
        + " Nothing is removed until you press Apply on the Clean tab."
    )


def _a_source(text: str, p: ProfileResult, f: Facts) -> str | None:
    if not re.search(
        r"\b(?:who (?:owns|made|created|collected|wrote|published)|owner|source|origin|where (?:did|does|is)\b.*\b(?:come|from)|"
        r"whose data|data (?:is|comes) from|copyright|licen[cs]e|author)\b",
        text,
    ):
        return None
    return (
        f"A CSV file does not say who owns it or where it came from. What I know: the file is "
        f"{shown(f.file_name) or 'unnamed'}, about {_n(f.size_bytes)} bytes, with {_size(p)}. "
        "Keep the source and licence with your own notes; the report does not invent them."
    )


def _a_method(text: str, p: ProfileResult, f: Facts) -> str | None:
    if not re.search(
        r"\b(?:how (?:do|did|does|is|are|was|were)\b.*\b(?:you|it|this|these|they)\b.*\b(?:calculate[ds]?|compute[ds]?|work|check(?:ed)?|verif(?:y|ied)|decide|find|found|get|got|work out|worked out)|"
        r"what (?:logic|method|formula|algorithm|rules?|steps?)\b|which (?:logic|method|formula)\b|"
        r"how (?:can|do) i (?:trust|know)\b|can i trust|explain (?:the )?(?:method|logic|calculation))",
        text,
    ):
        return None
    done = (
        f"{f.cleaning_steps} approved cleaning step{'s' if f.cleaning_steps != 1 else ''} so far"
        if f.cleaning_steps
        else "no cleaning applied so far"
    )
    return (
        "How it works: each request becomes one fixed recipe (for example 'mean of amount for each region'), "
        "run on a copy of your data. Empty cells are ignored, never counted as zero. Then a second, separate "
        "program recalculates the same figure from the raw rows, and a result is only shown as checked (and "
        f"only exported) when both agree. Status now: {f.checked}; {done}. Each result card has a 'How this "
        "was calculated' section with its exact recipe and the rows used."
    )


def _a_reliable(text: str, p: ProfileResult, f: Facts) -> str | None:
    if not re.search(
        r"\b(?:reliable|trustworthy|good quality|data quality|clean enough|any problems?|problems? (?:in|with)|issues?|is (?:this|the) data (?:ok|okay|good|clean|correct))\b",
        text,
    ):
        return None
    miss = _missing_total(p)
    cells = max(p.rows * p.columns, 1)
    bits = [
        f"{_plural(miss, 'empty cell')} ({miss / cells:.1%}), {_plural(p.duplicate_rows, 'repeated row')}, "
        f"{_plural(len(p.constant_columns), 'column')} with one value throughout."
    ]
    if f.findings:
        bits.append("Worth a look: " + " ".join(f.findings[:3]))
    bits.append(
        "I can tell what is odd inside the file, not whether the people who collected it were right; "
        "that needs the source."
    )
    return " ".join(bits)


def _a_important(text: str, p: ProfileResult, f: Facts) -> str | None:
    if not re.search(
        r"\b(?:most|more|very|which)\b.*\bimportant\b.*\b(?:columns?|fields?|variables?|features?)\b|"
        r"\b(?:columns?|fields?|variables?|features?)\b.*\b(?:matters?|most important|important)\b|\bkey (?:columns?|drivers?)\b",
        text,
    ):
        return None
    return (
        "'Important' depends on what you want to find out, so I do not pick one column. To rank columns by how "
        "much they help explain one column, use Predict > 'Predict <column>' (it lists what mattered and how far "
        "to trust it). The Overview's correlation table shows which pairs of number columns move together."
    )


def _a_summary(text: str, p: ProfileResult, f: Facts) -> str | None:
    if re.search(
        r"\b(?:summari[sz]e|summary|overview|describe|what(?:'s| is) (?:in )?(?:this|the|my) (?:data|file|dataset|table|csv)|"
        r"(?:what|tell me)\b.*\b(?:data|file|dataset)\b.*\babout\b|about (?:this|the|my) (?:data|file|dataset)|"
        r"tell me (?:about )?(?:this|the|my) (?:data|file|dataset)|insights?)\b",
        text,
    ) and not _has_column_word(text, p):
        return _overview(p, f.findings)
    return None


def _has_column_word(text: str, p: ProfileResult) -> bool:
    return _column_in(text, p) is not None


def _a_column(text: str, p: ProfileResult, f: Facts) -> str | None:
    c = _column_in(text, p)
    if c is None:
        return None
    if re.search(
        r"\b(?:tell me about|describe|what (?:is|are|does)|explain|details? (?:of|about)|info(?:rmation)? (?:on|about)|about|meaning of|means?)\b",
        text,
    ) and not re.search(
        r"\b(?: by |average|avg|sum|total|totals|median|trend|count|rate|top|compare|predict|minimum|maximum|percent|percentage|share|ratio|correlat\w*|ausat|kitna|kitne|kul|yog)\b",
        " " + text + " ",
    ):
        return _describe_column(c, p)
    return None


_ANSWERS: tuple[Answer, ...] = (
    _a_rows_cols,
    _a_removable,
    _a_columns,
    _a_missing,
    _a_duplicates,
    _a_source,
    _a_method,
    _a_reliable,
    _a_important,
    _a_column,
    _a_summary,
)


def answer_about(text: str, profile: ProfileResult, facts: Facts) -> str | None:
    """The answer to a question about the data, or ``None`` when ``text`` is not one."""
    low = " ".join(text.lower().split()).rstrip(".!? ")
    if not low or len(low) > 200:
        return None
    for rule in _ANSWERS:
        out = rule(low, profile, facts)
        if out:
            return out
    return None
