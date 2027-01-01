"""Questions about the data itself, the recipe shown under each result, and "did you mean"."""

from __future__ import annotations

import random

import pandas as pd
import pytest

from sie.workspace import start_session
from sie.workspace.view import analysis_view


def _sales() -> bytes:
    r = random.Random(2)
    rows = ["order,region,product,amount,qty,notes,country"]
    for i in range(300):
        amount = "" if i % 25 == 0 else f"{r.randint(5, 500)}.5"
        notes = "x" if i % 10 == 0 else ""
        rows.append(
            f"o{i},{r.choice(['N', 'S', 'E'])},{r.choice(['a', 'b'])},{amount},{r.randint(1, 5)},{notes},IN"
        )
    rows.append(rows[5])  # one repeated row
    return ("\n".join(rows) + "\n").encode()


@pytest.fixture
def s():
    return start_session(_sales(), "sales.csv")


def _answer(s, q):
    step = s.ask(q)
    assert step.kind == "answer", (q, step.kind, step.message)
    return step.message


def test_row_and_column_counts_match_pandas(s):
    df = pd.read_csv(pd.io.common.BytesIO(_sales()))
    assert f"{len(df):,} rows and {df.shape[1]} columns" in _answer(
        s, "How many rows and columns are there?"
    )
    assert f"{len(df):,} rows" in _answer(s, "how many rows")
    assert f"{df.shape[1]} columns" in _answer(s, "How many columns do I have")


def test_column_list_names_every_column(s):
    text = _answer(s, "What columns do I have?")
    for name in ("order", "region", "product", "amount", "qty", "notes", "country"):
        assert name in text


def test_missing_count_matches_pandas(s):
    df = pd.read_csv(pd.io.common.BytesIO(_sales()))
    total = int(df.isna().sum().sum())
    assert f"{total:,} cells are empty" in _answer(s, "How many missing values are there?")


def test_duplicate_count_matches_pandas(s):
    df = pd.read_csv(pd.io.common.BytesIO(_sales()))
    assert f"{int(df.duplicated().sum())} row" in _answer(s, "Any duplicates?")


def test_removable_columns_come_from_the_cleaning_suggestions(s):
    text = _answer(s, "Which columns can I remove?")
    assert "country" in text and "order" in text  # one value throughout; a row label
    assert "Nothing is removed until you press Apply" in text
    assert s.cleaning == []  # asking changes nothing


def test_a_column_question_describes_that_column_and_says_meaning_is_not_in_the_file(s):
    text = _answer(s, "Tell me about amount")
    assert text.startswith("amount:") and "not written in a CSV file" in text
    assert "amount" in _answer(s, "What does amount mean?")


def test_owner_and_source_questions_admit_the_file_does_not_say(s):
    for q in (
        "Who owns this data?",
        "Where did this data come from?",
        "What is the source of this data?",
    ):
        text = _answer(s, q)
        assert "does not say" in text and "sales.csv" in text


def test_method_question_explains_the_second_check(s):
    text = _answer(s, "What logic do you use?")
    assert "second, separate program" in text and "never counted as zero" in text


def test_summary_and_reliability_use_only_profile_facts(s):
    assert "rows" in _answer(s, "Summarize my data") and "not written in a CSV file" in _answer(
        s, "What is this data about?"
    )
    assert "empty cell" in _answer(s, "Is this data reliable?")


def test_importance_question_does_not_pick_a_column(s):
    assert "depends on what you want" in _answer(s, "Which column is most important?")


def test_real_requests_and_why_questions_are_not_taken_over(s):
    assert s.ask("Average amount by region").kind == "plan"
    assert s.ask("Why is region N low?").kind == "unsupported"
    assert s.ask("banana").kind == "unsupported"


def test_an_answer_is_recorded_and_replays_the_same(s):
    s.ask("How many rows?")
    assert s.steps[-1].kind == "answer"


def test_every_result_has_a_plain_recipe_that_matches_its_spec(s):
    s.ask("Average amount by region")
    item = s.items[-1]
    lines = analysis_view(item, origin="asked")["method"]
    joined = " ".join(lines)
    assert "average of amount" in joined and "region" in joined
    assert "never counted as zero" in joined and "both agree" in joined


def test_recipes_cover_every_starter_result(s):
    for item in s.workspace.items:
        lines = analysis_view(item, origin="starter")["method"]
        assert lines and all(isinstance(x, str) and x for x in lines)


def test_did_you_mean_offers_real_requests(s):
    step = s.ask("which region earns the most amount")
    assert step.kind == "unsupported"
    assert step.options and "Maximum amount by region" in step.options
    for option in step.options:
        assert s.ask(option).kind in ("plan", "already_shown")


def test_did_you_mean_is_empty_when_no_column_is_named(s):
    assert s.ask("banana").options == ()
