"""Spelling variants and symbol-laden numbers: expected values worked out by hand, each step checked by
the independent verifier, and suggested only when it would really help."""

from __future__ import annotations

import pytest

from sie.datasets import Limits, LoadOptions, open_dataset, profile
from sie.datasets.models import OperationError
from sie.workspace import cleaning as cl
from sie.workspace.clean_verify import verify_cleaning

# region: North x3 (one with a trailing space), north x1, NORTH x1 (-> "North", 5 cells, 4 spellings,
# wait: "North", "North ", "north", "NORTH" = 4 spellings -> 1), South x2 ("South","south"), blank x1
CSV = (
    b"region,price,share\n"
    b'North,"$1,200.50",5%\n'
    b"North ,$10,12.5%\n"
    b'north,"$2,000",7%\n'
    b"NORTH,$3.25,0%\n"
    b"North,$4,10%\n"
    b'South,"$1,000",20%\n'
    b"south,$6,1%\n"
    b",$7,2%\n"
)


def ds():
    return open_dataset(CSV, "t.csv", LoadOptions(), Limits())


def test_variants_take_the_most_frequent_spelling_and_blanks_stay_blank():
    step = cl.StandardiseText(column="region")
    out = cl.apply_steps(ds(), [step])
    assert out.dataset.frame["region"].tolist()[:7] == ["North"] * 5 + ["South", "South"]
    assert cl._null(out.dataset.frame["region"].tolist()[7], out.dataset)
    e = out.entries[0]
    assert (e["cells_changed"], e["distinct_before"], e["distinct_after"]) == (4, 6, 2)
    # the loaded data is untouched
    assert ds().frame["region"].tolist()[1] == "North "


def test_a_tie_goes_to_the_spelling_seen_first():
    data = open_dataset(b"c\nB\nb\nA\na\n", "t.csv", LoadOptions(), Limits())
    out = cl.apply_steps(data, [cl.StandardiseText(column="c")])
    assert out.dataset.frame["c"].tolist() == ["B", "B", "A", "A"]


def test_a_number_column_is_refused():
    data = open_dataset(b"c\n1\n2\n", "t.csv", LoadOptions(), Limits())
    steps = [cl.TextToNumber(column="c"), cl.StandardiseText(column="c")]
    with pytest.raises(OperationError):
        cl.apply_steps(data, steps)


def test_symbols_are_ignored_only_when_asked():
    plain = cl.TextToNumber(column="price", decimal=".", thousands=",")
    with pytest.raises(OperationError):
        cl.apply_steps(ds(), [plain])
    step = cl.TextToNumber(column="price", decimal=".", thousands=",", symbols=True)
    out = cl.apply_steps(ds(), [step])
    assert out.dataset.frame["price"].tolist() == [1200.5, 10, 2000, 3.25, 4, 1000, 6, 7]
    pct = cl.apply_steps(ds(), [cl.TextToNumber(column="share", symbols=True)])
    assert pct.dataset.frame["share"].tolist() == [5, 12.5, 7, 0, 10, 20, 1, 2]  # 5% -> 5, not 0.05


def test_both_steps_pass_the_independent_check():
    steps = [
        cl.StandardiseText(column="region"),
        cl.TextToNumber(column="price", decimal=".", thousands=",", symbols=True),
        cl.TextToNumber(column="share", symbols=True),
    ]
    source = ds()
    out = cl.apply_steps(source, steps)
    assert verify_cleaning(source, steps, out.dataset, out.entries).status == "verified"


def test_a_wrong_result_is_caught_by_the_check():
    steps = [cl.StandardiseText(column="region")]
    source = ds()
    out = cl.apply_steps(source, steps)
    out.dataset.frame.loc[out.dataset.frame.index[0], "region"] = "Nrth"
    assert verify_cleaning(source, steps, out.dataset, out.entries).status == "unverified"


def test_suggestions_offer_exactly_these_steps():
    source = ds()
    got = {x.id: x for x in cl.suggest(source, profile(source), "sha")}
    assert got["standardise_text:region"].step == cl.StandardiseText(column="region")
    for col in ("price", "share"):
        st = got[f"text_to_number:{col}"].step
        assert isinstance(st, cl.TextToNumber) and st.symbols is True
    assert "$" in got["text_to_number:price"].label


def test_no_variant_suggestion_when_spellings_are_already_one():
    data = open_dataset(b"c\nA\nB\nA\n", "t.csv", LoadOptions(), Limits())
    got = {x.id for x in cl.suggest(data, profile(data), "sha")}
    assert "standardise_text:c" not in got


def test_sentences_for_people():
    source = ds()
    out = cl.apply_steps(source, [cl.StandardiseText(column="region")])
    text = cl.describe(out.entries[0], "sha")
    assert "6" in text and "2" in text and "region" in text
    out = cl.apply_steps(source, [cl.TextToNumber(column="share", symbols=True)])
    assert "5% is now 5" in cl.describe(out.entries[0], "sha")
