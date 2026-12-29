"""Manufacturing table reader, preserving ratings, SPICE metadata and device roles.

This module never executes simulation fields. Literal values are evidence only.
The caller must bind board identity, revision, document digest and footprint.
"""
from pathlib import Path
from decimal import Decimal
from collections import defaultdict
from io import StringIO
import csv
import re
import sys

_AGENT = str(Path(__file__).resolve().parents[2])
if _AGENT not in sys.path:
    sys.path.insert(0, _AGENT)
from staged09.production import bom as prior

_ATTRS = {"SPICEPREFIX", "SPICEMODEL", "SPICEVALUE", "SPICETYPE", "SPICELINE", "SPICEPARAMS",
          "SPICE_PREFIX", "SPICE_MODEL", "SPICE_MODEL_NAME", "SPICE_TYPE", "POPULARITY"}
_VOLTAGE = {"VOLTAGE_RATING", "RATED_VOLTAGE", "VOLTAGE", "VOLTAGERATING"}
_TOLERANCE = {"TOLERANCE", "TOL"}
_TRIM = re.compile(r"TRIMM|TRIM[-_ ]?(?:POT|RES)|POTENTIOMETER|(?:^|\W)POT(?:\W|$)", re.I)
_E = re.compile(r"(\d{1,9}(?:\.\d{1,6})?)[Ee]")
_NUMBER = r"(?:\d{1,6}(?:\.\d{1,6})?|\.\d{1,6})"
_RATING = re.compile(r"(?:\s*[,/]\s*|\s+)(?:(%s)\s*[vV]|(?:±|\+/-)?(%s)\s*%%)$" % (_NUMBER, _NUMBER))
_CODE = re.compile(r"(?=.*\d)(?=.*[A-Z])[A-Z0-9][A-Z0-9._+-]{5,59}")


def rated(kind, label):
    """Return (ohms or pF, nominal voltage in V, tolerance in percent).

    E is accepted only as a final explicit resistor suffix. No bare capacitance,
    exponent notation, alternative values, quantities or unlabelled ratings.
    """
    unknown = (None, None, None)
    if not isinstance(label, str) or len(label) > 160 or kind not in ("R", "C"):
        return unknown
    token = label.strip()
    ratings = {}
    while match := _RATING.search(token):
        unit = "V" if match[1] else "%"
        number = float(Decimal(match[1] or match[2]))
        if unit in ratings or not 0 < number <= (100 if unit == "%" else 1e5):
            return unknown
        ratings[unit] = number
        token = token[:match.start()].strip()
    if any(c in token for c in ("%", "/", "±", "\n", "\r")):
        return unknown
    marker = _E.fullmatch(token) if kind == "R" else None
    q = float(Decimal(marker[1])) if marker else prior.quantity(kind, token)
    return (q, ratings.get("V"), ratings.get("%")) if q is not None else unknown


def _headers(raw, fields):
    """Recover extension names with exactly the same boundaries as the previous parser."""
    if raw.startswith(b"PK\x03\x04"):
        sheet = prior._xlsx(raw)
    else:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16")
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("gb18030")
        lines = text.splitlines()
        for line in lines[:40]:
            if "\t" not in line and prior._CAM.match(line):
                return [s.upper() for s in line.split()]
        for delim in (",", ";", "\t", "|"):
            if any(delim in line and any(prior._field(s.strip(" \"")) == "ref" for s in line.split(delim))
                   for line in lines[:40]):
                sheet = list(csv.reader(StringIO(text, newline=""), delimiter=delim, strict=True))[:40]
                break
        else:
            raise ValueError("no matching table header")
    for row in sheet[:40]:
        if [prior._field(s.strip()) for s in row] == fields:
            return [s.strip().upper() for s in row]
    raise ValueError("different extension schema")


def _metadata(names, fields, cells, record, kind):
    data = defaultdict(set)
    problems = set(record["conflicts"])
    for key, cell in zip(names, cells):
        if cell:
            data[key].add(cell)
    attrs = {}
    for key in sorted(data.keys() & _ATTRS):
        if len(data[key]) != 1:
            problems.add("ambiguous_attribute")
            continue
        value, = data[key]
        if len(value) > 160 or value[0] in "=@+" or any(ord(c) < 32 for c in value):
            problems.add("invalid_attribute")
            continue
        attrs[key] = value
    selectors = {cell for field, cell in zip(fields, cells) if field == "device" and cell}
    if len(selectors) > 1:
        problems.add("ambiguous_device")
    role = "passive" if kind in ("R", "C") else "other"
    descriptors = [s for name, s in zip(fields, cells) if name in ("device", "package", "notes")]
    trimmer = None
    if kind == "R" and any(_TRIM.search(s) for s in descriptors):
        role = "trimmer"
        label = record["label"].upper()
        code = record["mpn"]
        if _CODE.fullmatch(label) and rated("R", label)[0] is None:
            if code and code != label:
                problems.add("trimmer_identity")
            elif code == label or record["package"].upper() == label or any(
                    field == "device" and s.upper() == label for field, s in zip(fields, cells)):
                trimmer = label
        elif _CODE.fullmatch(code) and code == record["package"].upper():
            trimmer = code

    q, volts, tol = rated(kind, record["label"])
    numbers = {"V": set(), "%": set()}
    for field, cell in zip(fields, cells):
        if field in {"comment", "value"} and cell:
            alt, v, t = rated(kind, cell)
            if alt is not None and q is not None and alt != q:
                problems.add("multiple_values")
            if v is not None:
                numbers["V"].add(v)
            if t is not None:
                numbers["%"].add(t)
    for tags, unit in ((_VOLTAGE, "V"), (_TOLERANCE, "%")):
        for name in data.keys() & tags:
            for text in data[name]:
                if text.upper() in prior._EMPTY:
                    continue
                match = re.fullmatch((r"(%s)\s*[vV]" if unit == "V" else r"(?:±|\+/-)?(%s)\s*%%") % _NUMBER, text)
                if not match or not 0 < float(match[1]) <= (100 if unit == "%" else 1e5):
                    problems.add("ambiguous_rating")
                else:
                    numbers[unit].add(float(match[1]))
    if any(len(values) > 1 for values in numbers.values()):
        problems.add("rating_disagreement")
    for field, val in (("V", volts), ("%", tol)):
        if val is not None:
            numbers[field].add(val)
    usable = not problems and not record["dnp"]
    record.update(q=q if usable and role == "passive" else None,
                  voltage=next(iter(numbers["V"]), None) if usable else None,
                  tolerance=next(iter(numbers["%"]), None) if usable else None,
                  device=next(iter(selectors), "") if usable else "",
                  role=role, trimmer=trimmer if usable else None, attrs=attrs if usable else {},
                  conflicts=sorted(problems))


def load(raw: bytes) -> dict[str, dict]:
    """Keep legacy structural, quantity, population and duplicate protections."""
    records = prior.load(raw)
    fields, rows = prior._parse(raw)
    names = _headers(raw, fields)
    if len(names) != len(fields):
        raise ValueError("ambiguous metadata boundaries")
    for cells in rows:
        for ref in prior._names(cells[fields.index("ref")]):
            record = records[ref]
            kind = ref[0] if prior._RC.fullmatch(ref) else ""
            _metadata(names, fields, cells, record, kind)
    return records
