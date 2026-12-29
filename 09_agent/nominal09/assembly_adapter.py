"""Match two assembly CSV exports, kept separate from the EAGLE-only blind interface.

Units are ohms and pF. Table format errors raise ValueError. A questionable line
quarantines its references, even when a second line names the same part.
"""
import csv
from decimal import Decimal
from io import StringIO
import re

_COMPONENTS = ("Component Type", "Value", "Designator", "Footprint", "Part Details")
_DISTRIBUTOR = ("Qty", "Value", "Digikey", "Device", "Package", "Parts", "Description")

# Distributor identifiers include packaging. Do not trim arbitrary -ND strings.
_DIGIKEY = {
    "276-CL10B104KB8NNNLCT-ND": ("CL10B104KB8NNNL", "C", 100000, "0603"),
    "RMCF0805JG10K0CT-ND": ("RMCF0805JG10K0", "R", 10000, "0805"),
}
_ABSENT = re.compile(
    r"\b(?:DNP|DNI|DNS|DNL|DNF|NF|NC|DNU|NO[ _-]*FIT|N/?A|TBD|"
    r"NOT[ _-]*(?:FIT(?:TED)?|POPULATED|MOUNTED|INSTALLED|USED)|"
    r"DO[ _-]*NOT[ _-]*(?:POPULATE|INSTALL|MOUNT|FIT|STUFF)|OPTIONAL)\b",
    re.I,
)
_RC = re.compile(r"[RC][1-9]\d{0,5}", re.ASCII)
_PART = re.compile(r"[A-Z0-9][A-Z0-9.-]{2,69}", re.ASCII)
_NUMBER = r"([0-9]{1,12}(?:\.[0-9]{1,12})?)\s*"


def _quantity(kind, value):
    if kind == "C":
        match = re.fullmatch(_NUMBER + r"([pnuµμm])[Ff]", value)
        scales = {"p": 1, "n": 1000, "u": 10**6, "µ": 10**6, "μ": 10**6, "m": 10**9}
    else:
        if value.casefold() == "zero ohm":
            return 0.0
        match = re.fullmatch(_NUMBER + r"([RkKM]?)(?:(?i:ohms?)|Ω)?", value)
        scales = {"": 1, "R": 1, "k": 1000, "K": 1000, "M": 10**6}
        if match and match[1] == value:
            return None  # bare number with no scale or explicit resistance unit
    if not match:
        return None
    amount = Decimal(match[1]) * scales[match[2]]
    if kind == "C" and not amount:
        return None
    return float(amount)


def _entry(row, distributor, refs):
    if _ABSENT.search(" ".join(row).replace("_", " ")):
        return
    kind = refs[0][0]
    if not all(_RC.fullmatch(r) and r[0] == kind for r in refs):
        return
    q = _quantity(kind, row[1])
    if q is None:
        return
    if distributor:
        if row[0] != str(len(refs)):
            return
        code = _DIGIKEY.get(row[2])
        if not code:
            return
        mpn, expected, nominal, body = code
        if kind != expected or q != nominal or row[4] not in (body, body.lstrip("0"), kind + body):
            return
    else:
        category = {"SMT Resistor": "R", "SMT Capacitor": "C"}.get(row[0])
        mpn = row[4]
        if (category != kind or not _PART.fullmatch(mpn) or not re.search(r"[A-Z]", mpn)
                or not re.search(r"\d", mpn) or mpn.endswith("-ND") or "--" in mpn):
            return
    return {"q": q, "mpn": mpn}


def load(raw: bytes) -> dict[str, dict]:
    """Return only unambiguous fitted R/C records with an explicit part number."""
    if not isinstance(raw, bytes) or not raw or len(raw) > 1_000_000 or b"\0" in raw:
        raise ValueError("expected a bounded UTF-8 CSV")
    try:
        reader = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = tuple(next(reader, ()))
        distributor = header in (_DISTRIBUTOR, _DISTRIBUTOR + ("",))
        if header != _COMPONENTS and not distributor:
            raise ValueError("unsupported assembly header")
        result, seen, blocked = {}, set(), set()
        for cells in reader:
            if not cells:
                continue
            if len(cells) != len(header) or (header[-1] == "" and cells[-1].strip()):
                raise ValueError("invalid assembly row")
            row = [cell.strip() for cell in cells]
            names = row[5 if distributor else 2].upper()
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*(?:\s*,\s*[A-Z][A-Z0-9_]*|\s+[A-Z][A-Z0-9_]*)*", names):
                raise ValueError("ambiguous assembly references")
            refs = re.split(r"\s*,\s*|\s+", names)
            rc = {r for r in refs if _RC.fullmatch(r)}
            if not rc:
                continue
            record = _entry(row, distributor, refs)
            if not record or len(rc) != len(refs):
                blocked.update(rc)
            blocked.update(seen & rc)
            seen.update(rc)
            if record:
                result.update({r: record.copy() for r in rc})
        return {r: v for r, v in sorted(result.items()) if r not in blocked}
    except csv.Error as exc:
        raise ValueError("invalid assembly CSV") from exc

