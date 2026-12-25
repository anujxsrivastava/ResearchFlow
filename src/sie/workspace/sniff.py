"""Work out how a text file is written (encoding and column separator) from its first bytes, so a file
saved by Excel in a European or Indian locale (semicolons, Windows-1252) opens without any options.

Deterministic and conservative: UTF-8 is kept when it fits; the separator must give the same number of
columns (more than one) on most of the first lines, otherwise a comma is used as before. What was
chosen is shown to the person (``describe``)."""

from __future__ import annotations

import codecs
import csv
import io

from sie.datasets.models import LoadOptions

HEAD_BYTES = 65_536
SAMPLE_LINES = 30
CANDIDATES = (",", ";", "\t", "|")
SEPARATOR_NAMES = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}
ENCODING_NAMES = {
    "utf-8": "UTF-8",
    "cp1252": "Windows-1252 (Western European, as saved by Excel)",
    "latin-1": "Latin-1",
    "utf-16": "UTF-16",
}


def _encoding(head: bytes) -> str:
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    try:
        codecs.getincrementaldecoder("utf-8")().decode(
            head, final=False
        )  # a cut last character is fine
        return "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        head.decode("cp1252")
        return "cp1252"
    except UnicodeDecodeError:
        return "latin-1"


def _lines(text: str, cut: bool) -> list[str]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if cut and len(lines) > 1:
        lines = lines[:-1]  # the last line of a cut-off head may be incomplete
    return lines[:SAMPLE_LINES]


def _delimiter(lines: list[str]) -> str:
    best, best_key = ",", (0, 0)
    for cand in CANDIDATES:
        try:
            counts = [len(r) for r in csv.reader(io.StringIO("\n".join(lines)), delimiter=cand)]
        except csv.Error:
            continue
        if not counts:
            continue
        common = max(set(counts), key=lambda c: (counts.count(c), c))
        if common < 2 or counts.count(common) < 0.8 * len(counts):
            continue
        key = (counts.count(common), common)
        if key > best_key:
            best, best_key = cand, key
    return best


def detect_options(head: bytes) -> LoadOptions:
    encoding = _encoding(head)
    text = head.decode(encoding, errors="replace").lstrip("\ufeff")
    return LoadOptions(
        delimiter=_delimiter(_lines(text, cut=len(head) >= HEAD_BYTES)),
        encoding=encoding,
    )


def describe(options: LoadOptions) -> list[str]:
    """What differs from the plain default, in words for the person (empty for a UTF-8 comma file)."""
    out = []
    if options.encoding.lower().replace("_", "-") not in ("utf-8", "utf8", "utf-8-sig", "utf8-sig"):
        out.append(f"text encoding: {ENCODING_NAMES.get(options.encoding, options.encoding)}")
    if options.delimiter != ",":
        out.append(
            f"columns separated by a {SEPARATOR_NAMES.get(options.delimiter, options.delimiter)}"
        )
    return out
