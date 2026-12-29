"""Normalize single-designator EAGLE Part lists without consulting drawings."""
from io import StringIO
import csv
import re

_HEADER = ["Part", "Value", "Device", "Package", "Description"]
_FIXED = re.compile(r"^ *Part +Value +Device +Package +Description(?: +|$)")
_MAX = 4_000_000


def _fixed(lines, index):
    cells = list(re.finditer(r"\S+", lines[index]))
    edges = [0, *(x.start() for x in cells[1:])]
    rows = [[x.group() for x in cells]]
    for line in lines[index + 1:]:
        if not line.strip():
            continue
        if "\t" in line or any(i <= len(line) and line[i-1] != " " for i in edges[1:]):
            raise ValueError("ambiguous Part list column boundaries")
        rows.append([line[a:b].strip() for a, b in zip(edges, edges[1:] + [None])])
    return rows


def _preamble(lines, index):
    titles = [t.strip() for t in lines[:index] if t.strip() and not re.match(
        r"(?i)^\s*(Partlist exported from |Stückliste exportiert aus )", t)]
    if len(titles) > 1 or any(re.search(r"[,;\t]|\s{2,}|(?i:\b(?:Parts?|Ref|Qty|Device|Designator)\b)",
                                        t) for t in titles):
        raise ValueError("ambiguous Part list preamble")


def _single(lines):
    for i, line in enumerate(lines[:40]):
        if _FIXED.match(line):
            _preamble(lines, i)
            return _fixed(lines, i)
        if not line.lstrip().startswith(("Part", '"Part"')):
            continue
        for delim in (",", ";", "\t", "|"):
            try:
                first = next(csv.reader([line], delimiter=delim, strict=True))
            except csv.Error:
                continue
            if [x.strip() for x in first[:5]] != _HEADER:
                continue
            _preamble(lines, i)
            try:
                source = StringIO("\n".join(lines[i:]), newline="")
                return [r for r in csv.reader(source, delimiter=delim, strict=True) if any(r)]
            except csv.Error as exc:
                raise ValueError("malformed Part list") from exc


def normalize(raw: bytes) -> bytes:
    """Return the original bytes unless an EAGLE one-part-per-line table is found.

    Check the archive digest before calling. Convert only the column layout,
    keeping labels, order, DNP, alternate attributes and duplicate rows intact.
    """
    if not isinstance(raw, bytes) or not (0 < len(raw) <= _MAX):
        raise ValueError("BOM length")
    if raw.startswith(b"PK\x03\x04"):
        return raw
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("gb18030")
    if "\x00" in text:
        raise ValueError("binary Part list")
    lines = text.splitlines()
    rows = _single(lines)
    if rows is None:
        return raw
    if not 2 <= len(rows) <= 20_001:
        raise ValueError("unexpected Part list size")
    header = rows[0]
    if any(name.lower().strip() in {"part", "parts", "ref", "reference", "designator"}
           for name in header[5:]):
        raise ValueError("conflicting Part list identifier")
    for row in rows[1:]:
        if len(row) != len(header):
            raise ValueError("unexpected Part list width")
        ref = row[0].strip()
        if not ref or re.search(r"[\s,;]", ref) or re.fullmatch(r"(?i)[RC]\d+[-–~][RC]\d+", ref):
            raise ValueError("expected a single designator")
    header[0] = "Parts"
    output = StringIO(newline="")
    csv.writer(output, lineterminator="\n").writerows(rows)
    return output.getvalue().encode("utf8")
