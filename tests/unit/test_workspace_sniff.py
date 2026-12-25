"""Files saved by Excel in a European locale (semicolons, Windows-1252) open without any option."""

from __future__ import annotations

import io

from sie.workspace import replay
from sie.workspace.session import open_stream
from sie.workspace.sniff import HEAD_BYTES, describe, detect_options

GERMAN = "Region;Stadt;Betrag;Anteil\nNörd;Köln;1.234,56;12,5%\nSüd;Bonn;2.000,00;7,0%\nNörd;Köln;10,5;3%\n"


def test_encoding_and_separator_are_found():
    o = detect_options(GERMAN.encode("cp1252"))
    assert (o.encoding, o.delimiter) == ("cp1252", ";")
    assert detect_options(GERMAN.encode("utf-8")).encoding == "utf-8"
    assert detect_options(b"a\tb\tc\n1\t2\t3\n4\t5\t6\n").delimiter == "\t"
    assert detect_options(b"a|b\n1|2\n3|4\n").delimiter == "|"
    assert detect_options("a,b\n1,2\n".encode("utf-16")).encoding == "utf-16"


def test_a_plain_comma_utf8_file_is_left_alone_and_says_nothing():
    o = detect_options("name,city\nZoë,Köln\nAnn,Bonn\n".encode())
    assert (o.encoding, o.delimiter) == ("utf-8", ",") and describe(o) == []
    assert detect_options(b"only\none\ncolumn\n").delimiter == ","


def test_a_semicolon_inside_quoted_text_does_not_fool_it():
    data = b'a,b\n"x;y;z",1\n"p;q;r",2\n'
    assert detect_options(data).delimiter == ","


def test_a_character_cut_in_half_at_the_end_of_the_head_is_still_utf8():
    data = ("a,b\n" + "ä,1\n" * 40000).encode()
    assert len(data) > HEAD_BYTES
    assert detect_options(data[:HEAD_BYTES]).encoding == "utf-8"


def test_the_whole_file_loads_and_says_how_it_was_read():
    session = open_stream(io.BytesIO(GERMAN.encode("cp1252")), "x.csv")
    ws = session.workspace
    assert [c.name for c in ws.profile.column_profiles] == ["Region", "Stadt", "Betrag", "Anteil"]
    assert any("Windows-1252" in t for t in ws.read_as) and any(
        "semicolon" in t for t in ws.read_as
    )
    assert ws.dataset.frame["Region"].tolist() == ["Nörd", "Süd", "Nörd"]
    labels = (
        [s.label for s in session.workspace.cleaning_suggestions]
        if hasattr(session.workspace, "cleaning_suggestions")
        else [
            s["label"]
            for s in session.suggestions() and [x.to_dict() for x in session.suggestions()]
        ]
    )
    assert (
        "Convert Betrag to numbers" in labels
    )  # 1.234,56 and 10,5: decimal comma is offered in one click


def test_a_replay_reads_the_file_the_same_way():
    data = GERMAN.encode("cp1252")
    session = open_stream(io.BytesIO(data), "x.csv")
    session.ask("Number of rows by Region")
    again = replay(data, "x.csv", session.history())
    assert again.sha256() == session.sha256()


def test_the_page_state_names_what_was_detected():
    from sie.workspace.view import session_view

    session = open_stream(io.BytesIO(GERMAN.encode("cp1252")), "x.csv")
    assert session_view(session)["source"]["read_as"] == session.workspace.read_as != []
