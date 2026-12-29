"""Read a pre-existing manufacturing BOM. No EDA source or expected answer is used.

q is in ohms (R) or pF (C). None is always a refusal to supply a nominal.
This adapter does not authorize a write. The caller binds the source/version,
checks board identity and reconciles package, supplier and catalogue evidence.
"""
from collections import defaultdict
import csv
from decimal import Decimal
from io import BytesIO, StringIO
import re
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

_MAX_BYTES = 4_000_000
_MAX_REFS = 20_000
_RC = re.compile(r"[RC]\d{1,7}", re.ASCII)
_DNP = re.compile(
    r"(?<![A-Z0-9])(?:DNP|DNI|DNL|DNF|DNU|DNS|NP|N/?C|TBD|TBC|OPTIONAL|"
    r"NO[ _-]*(?:FIT|LOAD|POP|MOUNT)|NOT[ _-]*(?:FITTED|POPULATED|INSTALLED|MOUNTED|STUFFED|USED)|"
    r"DO[ _-]*NOT[ _-]*(?:INSTALL|POPULATE|MOUNT|STUFF|FIT|PLACE))(?![A-Z0-9])|"
    r"不贴|空贴|不装|不焊|不安裝|不貼", re.I)
_EMPTY = {"", "-", "--", "N/A", "N.A.", "NONE", "NULL", "NAN", "?"}
_TRUE = {"Y", "YES", "TRUE", "1", "X"}
_FALSE = {"N", "NO", "FALSE", "0"}
_UNFITTED = {"DNP", "DNI", "DNS", "DNF", "DNL", "DNU", "N/A", "NOT FITTED"}
_FITTED = {"FITTED", "POPULATE", "FIT", "PLACE", "MOUNT"}
_KEYS = {
    "qty": "qty quantity count qtyperboard 数量 用量",
    "value": "value nominal partvalue componentvalue resistance capacitance 阻值 容值 元件值 参数",
    "comment": "comment 注释",
    "device": "device type componenttype",
    "ref": "ref refs refdes referencedesignator referencedesignators reference references parts "
           "designator designators position partrefs partreference 位号 元件位号",
    "package": "package footprint pattern case packagecase landpattern 封装",
    "mpn": "mpn mp mfrpn mfrpartnumber mfrpart mfrno manufacturerpartnumber manufacturerpn "
           "manufacturerpart manufacturernumber manufacturerpartno partno 原厂料号 制造商料号",
    "supplier": "lcsc lcscpart lcscpartnumber lcscpartno jlcpcbpart jlcpcbpartnumber digikey "
                "digikeypart digikeypartnumber mouser mouserpart mouserpartnumber supplierpartnumber "
                "supplierpart distributorpartnumber 立创编号 物料编码",
    "dnp": "dnp dni dnl dnf dns donotpopulate donotfit 不贴",
    "fitted": "mount populate fitted installed populated assemble fit 贴装",
    "notes": "note notes remarks remark description memo status 备注",
}
_FIELDS = {name.lower(): field for field, names in _KEYS.items() for name in names.split()}
_CAM = re.compile(r"^\s*Qty\s+Value\s+Device\s+Package\s+Parts\s+Description(?:\s|$)")


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def _field(label):
    key = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", label.lower())
    return _FIELDS.get(re.sub(r"^(mpn|mfrpartnumber|manufacturerpartnumber)\d+$", r"\1", key), "")


def _fixed(lines, i):
    header = lines[i]
    cells = list(re.finditer(r"\S+", header))
    offsets = [0] + [s.start() for s in cells[1:]] + [None]
    # CAM adds user attributes after the six standard columns. "VALUE" is
    # sometimes a library default, never a replacement for the installed Value.
    fields = [_field(s[0]) for s in cells]
    for j in range(6, len(fields)):
        if fields[j] in {"qty", "value", "ref", "device", "comment"}:
            fields[j] = ""
    rows = []
    for line in lines[i + 1:]:
        if not line.strip():
            continue
        _need(re.match(r"^\s*\d+\s+", line), "unexpected CAM record")
        row = [line[a:b].strip() for a, b in zip(offsets, offsets[1:])]
        _need(all(len(line) < b or line[b - 1].isspace() for b in offsets[1:6]), "CAM column drift")
        rows.append(row)
    return fields, rows


def _xlsx(data):
    """Read literal cells only. No macros, formulas, network or file extraction."""
    with ZipFile(BytesIO(data)) as z:
        members = z.infolist()
        _need(len(members) <= 200 and sum(x.file_size for x in members) <= 16_000_000,
              "oversized workbook")
        names = z.namelist()
        _need(len(names) == len(set(names)), "duplicate workbook entries")
        sheets = [name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)]
        _need(len(sheets) == 1, "expected exactly one worksheet")

        def tree(name):
            raw = z.read(name)
            _need(b"<!" not in raw and b"\0" not in raw, "unsafe worksheet XML")
            return ET.fromstring(raw)

        def strings(node):
            return "".join(x.text or "" for x in node.iterfind(".//{*}t"))

        shared = ([strings(x) for x in tree("xl/sharedStrings.xml").findall("{*}si")]
                  if "xl/sharedStrings.xml" in names else [])
        root = tree(sheets[0])
        _need(root.find(".//{*}mergeCell") is None, "merged cells")
        rows = []
        for r in root.findall(".//{*}sheetData/{*}row"):
            row = []
            for c in r.findall("{*}c"):
                loc = re.fullmatch(r"([A-Z]{1,2})\d+", c.get("r", ""))
                _need(loc and c.find("{*}f") is None, "missing cell address or formula")
                col = 0
                for ch in loc[1]:
                    col = col * 26 + ord(ch) - 64
                _need(len(row) < col <= 256, "unsupported column order")
                row.extend([""] * (col - len(row) - 1))
                v = c.findtext("{*}v", "")
                kind = c.get("t", "n")
                if kind == "s":
                    _need(v.isdigit() and int(v) < len(shared), "invalid string index")
                    v = shared[int(v)]
                elif kind == "inlineStr":
                    v = strings(c)
                else:
                    _need(kind in ("n", "str", "b"), "unsupported cell")
                row.append(v.strip())
            if any(row):
                rows.append(row)
            _need(len(rows) <= _MAX_REFS, "too many workbook rows")
        return rows


def _table(rows, sparse=False):
    for i, header in enumerate(rows[:40]):
        fields = [_field(h) for h in header]
        if "ref" not in fields or not set(fields) & {"value", "comment", "mpn", "supplier"}:
            continue
        _need(fields.count("ref") == 1 and fields.count("qty") <= 1, "ambiguous columns")
        width = len(header)
        result = []
        for cells in rows[i + 1:]:
            if not any(cells):
                continue
            if sparse:
                cells = cells + [""] * max(0, width - len(cells))
            _need(len(cells) >= width and not any(cells[width:]), "BOM row length")
            result.append(cells[:width])
        return fields, result
    raise ValueError("unrecognized columns")


def _parse(data):
    if data.startswith(b"PK\x03\x04"):
        try:
            return _table(_xlsx(data), sparse=True)
        except (ET.ParseError, BadZipFile, RuntimeError, OSError, LookupError, OverflowError) as exc:
            raise ValueError("invalid workbook") from exc
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("gb18030")
    _need("\0" not in text, "binary input")
    lines = text.splitlines()
    for i, line in enumerate(lines[:40]):
        if "\t" not in line and _CAM.match(line):
            return _fixed(lines, i)
    for delim in (",", ";", "\t", "|"):
        if not any(delim in line and any(_field(s.strip(" \"")) == "ref" for s in line.split(delim))
                   for line in lines[:40]):
            continue
        try:
            rows = [[s.strip() for s in row]
                    for row in csv.reader(StringIO(text, newline=""), delimiter=delim, strict=True)]
        except csv.Error as exc:
            raise ValueError("invalid CSV") from exc
        return _table(rows)
    raise ValueError("unsupported assembly format")

def quantity(kind, label):
    """Read only explicit capacitance or resistance, never a value embedded in an MPN."""
    token = label.strip().replace("μ", "u").replace("µ", "u")
    token = re.sub(r"(?<=\d),(?=\d{1,2}(?:\D|$))", ".", token)
    token = re.sub(r"\s*[/, ]\s*(?:[±+-]?\d+(?:\.\d+)?%|\d+(?:\.\d+)?[vV])$", "", token)
    token = re.sub(r"(?i:ohms?)$|[ΩΩ]$", "", token).strip() if kind == "R" else re.sub(r"[fF]$", "", token).strip()
    if kind == "R":
        scale = {"": 1, "R": 1, "r": 1, "k": 1000, "K": 1000, "M": 10**6}
    elif kind == "C":
        scale = {"p": 1, "P": 1, "n": 1000, "N": 1000, "u": 10**6, "U": 10**6, "m": 10**9}
    else:
        return None
    decimal = re.fullmatch(r"(\d{1,12}(?:\.\d{1,12})?|\.\d{1,12})\s*([a-zA-Z]?)", token)
    inline = re.fullmatch(r"(\d{0,10})([a-zA-Z])(\d{1,12})", token)
    if decimal and decimal[2] in scale:
        value = Decimal(decimal[1]) * scale[decimal[2]]
    elif inline and inline[2] in scale:
        value = Decimal((inline[1] or "0") + "." + inline[3]) * scale[inline[2]]
    else:
        return None
    return float(value) if kind == "R" or value else None


def _names(text):
    _need(0 < len(text) < 64000, "missing or excessive reference group")
    refs = []
    for token in re.split(r"\s*[,;]\s*|\s+", text.upper().strip()):
        span = re.fullmatch(r"([RC])(\d{1,6})[-–~]\1(\d{1,6})", token)
        if span:
            start, end = int(span[2]), int(span[3])
            _need(0 < end - start <= 2000, "bad reference range")
            pad = len(span[2]) if span[2].startswith("0") else 0
            _need(not pad or len(span[3]) == pad, "inconsistent padding")
            refs.extend(span[1] + str(n).zfill(pad) for n in range(start, end + 1))
        else:
            _need(token and not re.match(r"^[RC]\d+[-–~]\d+$", token), "ambiguous designator")
            _need(not re.fullmatch(r"[RC]\d+[/+][RC]?\d+", token), "ambiguous reference group")
            refs.append(token)
        _need(len(refs) <= _MAX_REFS, "too many references")
    return refs


def package_size(name):
    """Return an EIA size only for unambiguous common SMD names."""
    hits = set(re.findall(r"(?<!\d)(0201|0402|0603|0805|1206|1210|1812|2010|2512)(?!\d)", name))
    if len(hits) == 1 and not re.search(r"(?i)(?:0201|0402|0603|0805|1206|1210|1812|2010|2512)\s*metric", name):
        return hits.pop()
    return ""


def _unique(items):
    return list(dict.fromkeys(s.strip().upper() for s in items if s.strip().upper() not in _EMPTY))


def _record(fields, row):
    by = defaultdict(list)
    for field, cell in zip(fields, row):
        if field and cell:
            by[field].append(cell.strip())
    _need(len(by["ref"]) == 1, "missing reference")
    refs = _names(by["ref"][0])
    problems = set()
    kinds = {r[0] if _RC.fullmatch(r) else "" for r in refs}
    kind = next(iter(kinds)) if len(kinds) == 1 else ""
    if len(kinds) != 1:
        problems.add("mixed_group")
    if len(refs) > 1 and re.search(r"[-–~]", by["ref"][0]) and "qty" not in fields:
        problems.add("unverified_range")
    if "qty" in fields and (not by["qty"] or not re.fullmatch(r"\d{1,6}(?:\.0+)?", by["qty"][0])
                            or Decimal(by["qty"][0]) != len(refs)):
        problems.add("quantity")
    dnp = any(_DNP.search(x) for key in ("value", "comment", "notes", "device", "mpn", "package", "supplier")
              for x in by[key])
    if "fitted" in fields and not by["fitted"]:
        problems.add("fitting_unknown")
    for key in ("dnp", "fitted"):
        for flag in {s.upper() for s in by[key]}:
            if flag not in _TRUE | _FALSE | _FITTED | _UNFITTED:
                problems.add("fitting_unknown")
            if flag in _UNFITTED or flag in (_TRUE if key == "dnp" else _FALSE):
                dnp = True
    if dnp:
        problems.add("not_fitted")
    codes = _unique(by["mpn"])
    if len(codes) > 1 or any(re.search(r"[,;|]|\s+[/+]\s+", x) for x in codes):
        problems.add("multiple_mpn")
    suppliers = _unique(by["supplier"])
    if len(suppliers) > 1:
        problems.add("multiple_supplier")
    packages = _unique(by["package"])
    sizes = {package_size(x) for x in packages} - {""}
    if len(sizes) > 1 or (len(packages) > 1 and any(not package_size(x) for x in packages)):
        problems.add("multiple_packages")
    for name in packages:
        if kind and re.match(r"^[RC][-_]?\d{4}\b", name) and name[0] != kind:
            problems.add("wrong_class")
        if len(set(re.findall(r"(?<!\d)(0201|0402|0603|0805|1206|1210|1812|2010|2512)(?!\d)", name))) > 1:
            problems.add("multiple_packages")
    if any(cell.startswith(("=", "@")) for field, cell in zip(fields, row) if field):
        problems.add("formula")
    labels = by["value"] or by["comment"]
    values = {quantity(kind, label) for label in labels} if kind else set()
    if len(values) > 1:
        problems.add("multiple_values")
    q = next(iter(values)) if len(values) == 1 else None
    if kind and q is not None and by["value"] and any(
            quantity(kind, x) not in (None, q) for x in by["comment"]):
        problems.add("multiple_values")
    return refs, dict(q=None if problems else q, label=labels[0] if labels else "",
                      mpn=codes[0] if len(codes) == 1 else "",
                      supplier=suppliers[0] if len(suppliers) == 1 else "",
                      package=by["package"][0] if by["package"] else "",
                      dnp=dnp, conflicts=sorted(problems))


def load(raw: bytes) -> dict[str, dict]:
    """Retain all designators for identity checks. Only unconflicted R/C values get q."""
    _need(isinstance(raw, bytes) and 0 < len(raw) <= _MAX_BYTES, "BOM length")
    fields, rows = _parse(raw)
    _need(0 < len(rows) <= _MAX_REFS, "empty or oversized BOM")
    seen = {}
    for row in rows:
        refs, info = _record(fields, row)
        for ref in refs:
            if ref in seen:
                old = seen[ref]
                conflicts = set(old["conflicts"]) | set(info["conflicts"]) | {"duplicate"}
                seen[ref] = dict(q=None, mpn="", package="", supplier="", label="",
                                 dnp=old["dnp"] or info["dnp"], conflicts=sorted(conflicts))
            else:
                seen[ref] = {**info, "conflicts": list(info["conflicts"])}
            _need(len(seen) <= _MAX_REFS, "total references")
    return dict(sorted(seen.items()))
