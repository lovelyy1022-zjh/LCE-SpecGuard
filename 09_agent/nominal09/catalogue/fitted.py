"""Infer fitted R/C nominal values independently of the two visible markings."""
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
from types import MappingProxyType

HERE = Path(__file__).resolve().parent
PREV = HERE.parents[1] / "arbscan09" / "evidence"
if str(PREV) not in sys.path:
    sys.path.insert(0, str(PREV))
import part_evidence as prev

op = prev.op
DIRECT = op._CODE | {"MFGPART#", "MFRPART", "MFGRPN", "MANUFACTURERPARTNUM",
                     "MFGPART", "MFGRPARTNO", "MFRNO", "MFGPARTNR", "制造商零件编号"}
GENERIC = {"PARTNO", "PARTNUMBER", "PARTNUM", "PART#", "PARTNR", "P/N", "PN", "料号"}
GENERIC = {op._key(k) for k in GENERIC}
MAKERS = op._MAKER | {"MANUFACTURE", "MANUF", "MFGNAME", "MFRNAME", "厂商"}
DIGEST = "172516d35c53cd5ca2f5dea12aa4cf68271e5534b2e23ef0d95478e23451ba02"


@lru_cache(maxsize=1)
def catalog():
    blob = (HERE / "models.json").read_bytes().replace(b"\r\n", b"\n")
    if sha256(blob).hexdigest() != DIGEST:
        raise ValueError("unverified manufacturer data")
    result = dict(prev.catalog())
    for number, item in json.loads(blob).items():
        entry = (item["vendor"], item["kind"], item["case"], item["q"], item["voltage"])
        if (number != prev.normal(number) or entry[3] <= 0 or
                result.setdefault(number, entry) != entry):
            raise ValueError("conflicting catalog specification")
    return MappingProxyType(result)


def _tag(name):
    raw = op._key(name)
    tag = re.sub(r"^(?:ALTERNATE|ALTERNATIVE|SECONDARY|ALT)|(?:ALTERNATE|ALT|\d+)$", "", raw)
    return tag, tag != raw


def identities(nodes, kind, case):
    """Alternate IDs can veto an explicit selection, never establish it."""
    marks = [set(), set()]
    names = [set(), set()]
    codes, makers = set(), set()
    generic = False
    if len(nodes) < 2:
        return
    for i, node in enumerate(nodes):
        for attr in node.findall("attribute"):
            tag, alternate = _tag(attr.get("name", ""))
            text = attr.get("value", "").strip()
            if not text:
                continue
            if tag in DIRECT | GENERIC:
                code = prev.normal(text)
                codes.add(code)
                if i < 2 and not alternate:
                    marks[i].add(code)
                    generic |= tag in GENERIC
            if tag in MAKERS:
                maker = op._maker(text)
                makers.add(maker)
                if i < 2 and not alternate:
                    names[i].add(maker)
            if tag in {"PACKAGE", "FOOTPRINT"} and prev.case_id(kind, text) != case:
                return
            if tag in {"DNP", "DNI", "DNO", "DNS", "DONOTFIT", "DNF"}:
                if text.upper() not in {"0", "FALSE", "NO"}:
                    return
    if len(codes) != 1 or len(makers) > 1 or not any(marks):
        return
    code, = codes
    both = all(marks)
    bound = any(a and b for a, b in zip(marks, names))
    chosen = prev.view_order.selector(nodes[0], kind, case)
    entry = catalog().get(code)
    if entry:
        brand, category, body, q, voltage = entry
        if category != kind or case != body or makers - {brand}:
            return
        if not (both or bound or chosen == {q}):
            return
    else:
        if generic or not bound:
            return
        brand, = makers
        parsed = op._decode(kind, brand, code)
        if not parsed or parsed[1] != case or chosen != {parsed[2]}:
            return
        q, voltage = parsed[2], None
    if chosen - {q}:
        return
    return dict(mpn=code, vendor=brand, case=case, q=float(q), voltage=voltage,
                dual=both, selected=bool(chosen), direct=bool(entry))


def hypothesis(ctx, ref):
    _, parts, doc, disputed, index, _ = ctx
    p = parts[ref]
    kind = p["kind"]
    if (kind not in {"R", "C"} or not re.fullmatch(kind + r"\d+", ref) or
            re.fullmatch(r"[RC]9\d{4}", ref) or not op.dl.joined(p) or
            op.dl.wires(p) & disputed or set(p["pads"]) & {"+", "-"}):
        return
    nodes = op.base._identity(doc, ref, p, index)
    case = prev.case_id(kind, p["pkg"])
    if not case or not op._lands(index, doc, nodes[1], case):
        return
    card = identities(nodes, kind, case)
    if not card:
        return
    if card["voltage"] and any((op.dl.power(n) or 0) >= card["voltage"]
                               for n in op.dl.wires(p)):
        return
    values = [op.dl.rated(p[k], kind) for k in ("sch", "pcb")]
    if not all(v and v[1] is None and v[0] > 0 for v in values) or values[0][0] != values[1][0]:
        return
    return dict(card, observed=float(values[0][0]))


def inspect(pair, only=None):
    catalog()
    ctx = op.base._parse(pair["sch"], pair["brd"])
    rows = {}
    for ref in ([only] if only is not None else sorted(ctx[1])):
        try:
            row = hypothesis(ctx, ref)
            if row:
                rows[ref] = row
        except (ArithmeticError, LookupError, ValueError, TypeError, AttributeError, StopIteration):
            continue
    return rows


def recover(pair):
    return {ref: row["q"] for ref, row in inspect(pair).items() if row["q"] != row["observed"]}


def verify(pair, ref, q):
    if isinstance(q, bool) or q is None:
        return False
    try:
        q = float(q)
    except (TypeError, ValueError, OverflowError):
        return False
    row = inspect(pair, ref).get(ref)
    return bool(row and math.isfinite(q) and q == row["observed"] == row["q"])
