"""Strict value recovery from fitted identifiers. No BOM, reference board or model opinions."""
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "oneside09") not in sys.path:
    sys.path.insert(0, str(ROOT / "oneside09"))
import one_proof as op
import view_order


@lru_cache(maxsize=1)
def catalog():
    blob = (ROOT / "independent09/supply/panasonic.json").read_bytes().replace(b"\r\n", b"\n")
    if sha256(blob).hexdigest() != "0da4c60d86291219a221aad3507d11cd4d3074280ffd6517c6f322f4601e2451":
        raise ValueError("unexpected catalog")
    db = {mpn: ("PANASONIC", "R", m["package"], m["ohms"], None)
          for mpn, m in json.loads(blob).items()}
    for suffix, q in [("22R0", 22), ("1000", 100), ("2200", 220), ("1001", 1000),
                      ("4701", 4700), ("4991", 4990)]:
        db["ERJ3EKF" + suffix + "V"] = ("PANASONIC", "R", "0603", q, None)
    db.update({
        "C0603C180J5GACTU": ("KEMET", "C", "0603", 18, 50),
        "CL10B104KB8NNNC": ("SAMSUNG", "C", "0603", 100000, 50),
        "CL10B105KP8NNNC": ("SAMSUNG", "C", "0603", 1000000, 10),
        "CL21A106KOFNNNE": ("SAMSUNG", "C", "0805", 10000000, 16),
    })
    return db


def normal(text):
    return re.sub(r"^ERA-", "ERA", op._code(text))


def case_id(kind, footprint):
    eia = re.fullmatch(r"EIA[-_ ]?([0-9]{4})", footprint.upper())
    if eia:
        return eia[1] if eia[1] in op._BODY else None
    return view_order.package(kind, footprint, "")


def identities(nodes, kind, case):
    """Selected technology may veto the instance. Duplicate file fields are not extra votes."""
    code_keys = op._CODE | {"MFGPART#", "MFRPART", "MFGRPN", "MANUFACTURERPARTNUM"}
    marked = [{normal(c) for c in op.base._attribute(n, code_keys)} for n in nodes]
    vendors = [{op._maker(v) for v in op.base._attribute(n, op._MAKER)} for n in nodes]
    all_codes = set.union(*marked)
    makers = set.union(*vendors)
    if len(all_codes) != 1 or len(makers) > 1 or not any(marked[:2]):
        return
    code, = all_codes
    chosen = view_order.selector(nodes[0], kind, case)
    maker = next(iter(makers), None)
    both = all(marked[:2])
    bound = any(x and y for x, y in zip(marked[:2], vendors[:2]))
    entry = catalog().get(code)
    if entry:
        brand, category, body, q, voltage = entry
        if category != kind or body != case or makers - {brand}:
            return
        if not (both or bound or chosen == {q}):
            return
    else:
        # A family rule alone cannot replace an exact catalog lookup.
        parsed = op._decode(kind, maker, code) if maker and bound else None
        if not parsed or parsed[1] != case or chosen != {parsed[2]}:
            return
        brand, q, voltage = maker, parsed[2], None
    if chosen - {q}:
        return
    for node in nodes:
        footprints = op.base._attribute(node, {"PACKAGE", "FOOTPRINT"})
        if any(case_id(kind, label) != case for label in footprints):
            return
        # Do not silently ignore alternate source fields such as MPN_2 and MFR2.
        for attr in node.findall("attribute"):
            tag = op._key(attr.get("name", ""))
            base = re.sub(r"^(?:ALT|ALTERNATE)|\d+$", "", tag)
            text = attr.get("value", "").strip()
            if not text:
                continue
            if base in code_keys and normal(text) != code:
                return
            if base in op._MAKER and op._maker(text) != brand:
                return
        if op.base._attribute(node, {"DNP", "DNI", "DNO", "DNS"}) - {"0", "FALSE", "NO"}:
            return
    return dict(mpn=code, vendor=brand, case=case, q=float(q), voltage=voltage,
                dual=both, selected=bool(chosen), direct=bool(entry))


def hypothesis(ctx, ref):
    _, parts, doc, bad, index, _ = ctx
    p = parts[ref]
    kind = p["kind"]
    if (kind not in {"R", "C"} or not re.fullmatch(kind + r"\d+", ref) or
            re.fullmatch(r"[RC]9\d{4}", ref) or not op.dl.joined(p) or
            op.dl.wires(p) & bad or set(p["pads"]) & {"+", "-"}):
        return
    nodes = op.base._identity(doc, ref, p, index)
    case = case_id(kind, p["pkg"])
    if not case or not op._lands(index, doc, nodes[1], case):
        return
    card = identities(nodes, kind, case)
    if not card:
        return
    if card["voltage"]:
        rails = [op.dl.power(net) for net in op.dl.wires(p)]
        if any(v and v >= card["voltage"] for v in rails):
            return
    # Only now compare both displayed values with the independently inferred target.
    values = [op.dl.rated(p[k], kind) for k in ("sch", "pcb")]
    if not all(v and v[1] is None and v[0] > 0 for v in values) or values[0][0] != values[1][0]:
        return
    return dict(card, observed=float(values[0][0]))


def inspect(pair, only=None):
    """Local evidence only. Operating limits and board acceptance are separate checks."""
    ctx = op.base._parse(pair["sch"], pair["brd"])
    rows = {}
    for ref in ([only] if only else sorted(ctx[1])):
        try:
            row = hypothesis(ctx, ref)
            if row:
                rows[ref] = row
        except (ArithmeticError, LookupError, ValueError, TypeError, AttributeError, StopIteration):
            continue
    return rows


def recover(pair):
    return {r: v["q"] for r, v in inspect(pair).items() if v["observed"] != v["q"]}


def verify(pair, ref, q):
    if isinstance(q, bool) or q is None:
        return False
    row = inspect(pair, ref).get(ref)
    return bool(row and math.isfinite(float(q)) and float(q) == row["q"] == row["observed"])
