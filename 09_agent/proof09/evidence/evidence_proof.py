"""Independent population veto and manufacturing arbitration for EAGLE copies.

No reference drawing, history, trial label or edit plan is needed to inspect a pair.
Call audit on each reopened state, then untouched before authorizing an output.
"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
import re
import sys

_ROOT = Path(__file__).resolve().parents[2]
for _path in (_ROOT, _ROOT/"iterate09"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import rail_audit as rails
from iterate_extra09 import footprint, markings
from position_scan import fitted, marked, numeric, package

load = rails.load
_RC = re.compile(r"[RC]\d+[A-Za-z]?", re.ASCII)
_OK = {"matched", "other", "dnp", "absent"}
_ELIGIBLE = {"unknown", "unreadable", "conflict"}
_IDENTITY = "corroborated identifier"


def _inventory(doc, bill):
    counts = [Counter(n.get("name") for n in doc[side].findall(path)) for side, path in
              (("sch", ".//parts/part"), ("brd", ".//elements/element"))]
    refs = set(bill) | set(counts[0]) | set(counts[1])
    gaps = {}
    for ref in sorted(r for r in refs if r and _RC.fullmatch(r)):
        item = bill.get(ref, {})
        n = [side[ref] for side in counts]
        # Do not ignore excess or one-sided objects, even on a DNP line.
        if n == [0, 0] and item.get("dnp") and set(item["conflicts"]) <= {"not_fitted"}:
            continue
        if n != [1, 1]:
            gaps[ref] = n
    return gaps


def population(pair, bill):
    """Unresolved R/C identities -> [schematic count, board count], regardless of q."""
    return _inventory(rails.anchors.parse_pair(pair), bill)


def original_number(mpn, stock, device):
    """Two complete identifiers must agree before checking the lossy field."""
    if not re.fullmatch(r"[1-9]\d{7,17}", device) or not re.fullmatch(r"\d{2,6}-"+device, stock):
        return False
    if not re.fullmatch(r"[1-9][,.]\d{4,12}[Ee][+]?\d{1,2}", mpn):
        return False
    try:
        value = Decimal(mpn.replace(",", "."))
        return value > 0 and Decimal(device).quantize(value) == value
    except InvalidOperation:
        return False


def _bound_device(doc, ref, part, element):
    """Select exactly one native library, device and footprint binding."""
    def one(nodes, name):
        node, = [n for n in nodes if n.get("name", "") == name]
        return node

    try:
        attrs = ("library", "library_urn", "override_package_urn", "override_locally_modified")
        if (not part.get("library") or any(part.get(k) != element.get(k) for k in attrs)
                or part.get("technology") or not element.get("package")):
            return
        a = one(doc["sch"].findall(".//schematic/libraries/library"), part.get("library"))
        b = one(doc["brd"].findall(".//board/libraries/library"), element.get("library"))
        if not a.get("urn") == b.get("urn") == part.get("library_urn"):
            return
        ds = one(a.findall("devicesets/deviceset"), part.attrib["deviceset"])
        device = one(ds.findall("devices/device"), part.get("device", ""))
        footprint_node = one(b.findall("packages/package"), element.get("package"))
        if ds.get("prefix") != ref[0] or device.get("package") != element.get("package"):
            return
        if any(n.get("populate", "yes") != "yes" or n.findall(".//variant")
               for n in (part, element, device)):
            return
        return a, ds, device, footprint_node
    except (ValueError, KeyError, TypeError):
        return


def _order_binding(doc, ref, part, element, code, stock=""):
    bound = _bound_device(doc, ref, part, element)
    if not bound or part.get("deviceset") != code or part.get("device"):
        return False
    _, _, device, _ = bound
    numbers, distributors = set(), set()
    for node in (part, element, device):
        for attr in node.findall(".//attribute"):
            name = re.sub("[^A-Z0-9]", "", attr.get("name", "").upper())
            value = attr.get("value", "").strip()
            if not value:
                continue
            if name in {"MPN", "MANUFACTURERPARTNUMBER", "MFRPARTNUMBER", "MFRPN"}:
                numbers.add(value)
            if name in {"MOUSER", "MOUSERPARTNUMBER"}:
                distributors.add(value)
    return numbers == {code} and (not stock or not distributors or distributors == {stock})


def _case_name(kind, token):
    """Only exact, class-qualified imperial identifiers; never substring matches."""
    group = "R|RES|RESISTOR" if kind == "R" else "C|CAP|CAPACITOR"
    m = re.fullmatch(rf"(?:({group})[-_]?)?(0201|0402|0603|0805|1206|1210|1812|2512)(?:[-_]({group}))?",
                     token.strip().upper())
    return m[2] if m and not (m[1] and m[3]) else None


def _same_lands(doc, ref, part, element, item, size):
    """An alias requires duplicate, identical two-pad geometries plus a class binding."""
    if (not size or _case_name(ref[0], element.get("package", "")) != size or
            item.get("device") and item["device"] != part.get("deviceset", "") + part.get("device", "")):
        return False
    bound = _bound_device(doc, ref, part, element)
    if not bound:
        return False
    library, family, device, board = bound
    gate = family.findall("gates/gate")
    if len(gate) != 1 or family.get("uservalue") != "yes" or part.get("override_locally_modified"):
        return False
    symbols = [n for n in library.findall("symbols/symbol") if n.get("name") == gate[0].get("symbol")]
    instances = [n for n in doc["sch"].findall(".//instances/instance") if n.get("part") == ref]
    if len(symbols) != 1 or len(instances) != 1 or instances[0].get("gate") != gate[0].get("name"):
        return False
    terminals = symbols[0].findall("pin")
    if (len(terminals) != 2 or {n.get("name") for n in terminals} != {"1", "2"}
            or any(n.get("direction") != "pas" for n in terminals)):
        return False
    links = device.findall("connects/connect")
    if len(links) != 2 or {(v.get("gate"), v.get("pin"), v.get("pad")) for v in links} != {
            (gate[0].get("name"), n, n) for n in ("1", "2")}:
        return False
    candidates = [p for p in library.findall("packages/package") if p.get("name") == board.get("name")]
    if len(candidates) != 1:
        return False

    def lands(node):
        if any(c.tag != "smd" and (c.tag in {"pad", "via", "polygon", "hole"}
               or c.get("layer") in {"1", "16"}) for c in node):
            raise ValueError("additional copper")
        pads = node.findall("smd")
        if len(pads) != 2 or {p.get("name") for p in pads} != {"1", "2"}:
            raise ValueError("not two lands")
        values = []
        for p in sorted(pads, key=lambda x: x.get("name")):
            x, y, length, width = [Decimal(p.attrib[k]) for k in ("x", "y", "dx", "dy")]
            if not (p.get("layer") == "1" and p.get("rot", "R0") == "R0" and
                    x.is_finite() and y == 0 and 0 < length < 10 and 0 < width < 10 and
                    length < 2*abs(x) < 10):
                raise ValueError("unknown pad")
            values.append((x, length, width, sorted(p.attrib.items())))
        if values[0][0] != -values[1][0] or values[0][1:3] != values[1][1:3]:
            raise ValueError("asymmetric lands")
        return values

    try:
        return lands(candidates[0]) == lands(board)
    except (ValueError, KeyError, ArithmeticError):
        return False


def _nominal(doc, ref, item, row, part, element):
    """Derive a target with both value attributes masked."""
    proof = row["barriers"]
    if item["dnp"] or item.get("role") != "passive" or set(row["evidence"])-{"mpn", "library", "bom", "catalog"}:
        return
    q = item["q"]
    kind, pkg = ref[0], element.get("package", "")
    code = part.get("deviceset", "")
    if (proof == ["BOM conflict"] and item["conflicts"] == ["multiple_mpn"] and
            original_number(item["mpn"], item["supplier"], code) and item["package"] == pkg and
            _order_binding(doc, ref, part, element, code, item["supplier"])):
        nominal = numeric(item["label"], kind)
        if (nominal and nominal == rails.bom.rated(kind, item["label"])[0]
                and all(v == nominal for v in row["evidence"].values())):
            return nominal, _IDENTITY
        return
    if not q or item["conflicts"] or any(v != q for v in row["evidence"].values()):
        return
    if not proof or not set(proof) <= {"package", "BOM MPN conflict"}:
        return
    if item.get("device") and item["device"].upper() != (code+part.get("device", "")).upper():
        return
    if "package" in proof:
        size = _case_name(kind, item["package"])
        if not (footprint.compatible(doc, ref, item) or _same_lands(doc, ref, part, element, item, size)):
            return
    if "BOM MPN conflict" in proof:
        record = fitted.catalog().get(fitted.prev.normal(item.get("mpn", "")))
        if not record or record[1] != kind or float(record[3]) != q:
            return
        if not (footprint.chip(doc, ref, record[2]) or _same_lands(doc, ref, part, element, item, record[2])):
            return
    return q, "physical package"

def _literal(doc, ref, item, row, part, element, pads):
    if (row["barriers"] or item["conflicts"] or not item["package"] or item["dnp"] or
            not package(item["package"], element.get("package", ""))):
        return
    label = item["label"]
    a, b = part.get("value"), element.get("value")
    if len(pads) == 3 and ref.startswith("R") and not row["evidence"]:
        match = re.fullmatch(r"(\S{1,12})\s+\((?:Trimmer|Trim Pot)\)", label, re.I)
        if match and not item["mpn"] and len(set(pads.values())) >= 2:
            q = numeric(match[1], "R")
            binding = _bound_device(doc, ref, part, element)
            if (binding and q and numeric(a or "", "R") == numeric(b or "", "R") == q and
                    re.fullmatch(r"R[-_]TRIMM(?:ER)?", part.get("deviceset", ""), re.I)):
                return "trimmer marking"
        return
    if len(pads) != 2 or len(set(pads.values())) != 2:
        return
    code = item.get("mpn", "")
    if (re.fullmatch(r"(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]{9,28}", code)
            and not row["evidence"] and code == label == a == b
            and _order_binding(doc, ref, part, element, code)):
        return "exact ordering code"
    if (not row["evidence"] or item["q"] is not None and
            set(row["evidence"].values()) == {item["q"]}) and markings.unchanged(doc, ref, item):
        return "literal marking"


def _resolve(doc, ref, item, row, part, element, pads):
    if len(pads) == 2 and len(set(pads.values())) == 2:
        decision = _nominal(doc, ref, item, row, part, element)
        if decision:
            q, reason = decision
            x, y = part.get("value", ""), element.get("value", "")
            left, right = numeric(x, ref[0]), numeric(y, ref[0])
            if left is None or right is None:
                return
            if left == right == q:
                row.update(state="matched")
            elif left == right and q > 0:
                target = marked(Fraction(str(q)), ref[0])
                if numeric(target, ref[0]) != q:
                    return
                row.update(state="mismatch", alarm="common:"+ref, target=target)
            elif left == q:
                row.update(state="split", alarm="value:"+ref, target=x)
            elif right == q:
                # The board-only writer must never overwrite the supported side.
                row.update(state="split", alarm="value:"+ref, target=None)
            else:
                return
            row.update(bom=True, resolvedBarriers=row["barriers"], barriers=[])
            row["evidence"]["bom"] = q
            return reason
    reason = _literal(doc, ref, item, row, part, element, pads)
    if reason:
        row.update(state="matched", verifiedLiteral=reason)
        return reason


def audit(pair, bill):
    out = rails.audit(pair, bill)
    doc = rails.anchors.parse_pair(pair)
    gaps = _inventory(doc, bill)
    out.update(population=gaps, arbitration={})
    rows = out["rows"]
    # Preserve all earlier alerts. A missing fitted identity can be known even
    # when its MPN, value or package cannot authorize reconstruction.
    alarms = set(out["alerts"])
    for ref, counts in gaps.items():
        item, row = bill.get(ref, {}), rows.get(ref)
        if (counts == [0, 0] and row and item and not item["dnp"]
                and not set(item["conflicts"]) & {"duplicate", "quantity", "fitting_unknown",
                                                   "unverified_range", "formula", "mixed_group"}):
            if not row.get("barriers"):
                if item["conflicts"]:
                    row["barriers"] = ["BOM conflict"]
                elif not item.get("q") or item.get("role") != "passive":
                    row["barriers"] = ["unverified nominal"]
            row.update(state="missing", alarm="lost:"+ref)
            alarms.add(row["alarm"])

    pending = [r for r, row in rows.items() if row["state"] in _ELIGIBLE and
               r in bill and r not in gaps and r not in out["bad"] and not bill[r]["dnp"]]
    if pending:
        _, _, _, expected, actual, _ = rails.anchors.connectivity(rails.anchors.electrical_data(doc))
        parts = {n.get("name"): n for n in doc["sch"].findall(".//parts/part")}
        elements = {n.get("name"): n for n in doc["brd"].findall(".//elements/element")}
        pads = defaultdict(dict)
        for (r, pad), net in expected.items():
            if net and [name for name, _ in actual.get((r, pad), [])] == [net]:
                pads[r][pad] = net
        for ref in pending:
            row = rows[ref]
            reason = _resolve(doc, ref, bill[ref], row, parts[ref], elements[ref], pads[ref])
            if reason:
                out["arbitration"][ref] = reason
                if row.get("verifiedLiteral"):
                    out["literal"][ref] = row["verifiedLiteral"]
                if row["alarm"]:
                    alarms.add(row["alarm"])
                    if row["target"]:
                        out["values"][row["alarm"]] = row["target"]

    totals = Counter(row["state"] for row in rows.values())
    # Only discharge row-level objections handled here, not a net or assembly veto.
    holds = (set(out["holds"]) - _ELIGIBLE) | (set(totals) - _OK)
    if gaps:
        holds.add("population disagreement")
    out.update(counts=dict(totals), holds=sorted(holds), alerts=sorted(alarms))
    return out


def untouched(pair, result, bill, edits):
    """Repeat the population scan regardless of upstream release/repair decisions."""
    gaps = population(pair, bill)
    reasons = set()
    if gaps:
        reasons.add("population disagreement")
    if result.get("population") != gaps:
        reasons.add("inventory drift")
    effective = dict(bill)
    changed = defaultdict(set)
    for edit in edits:
        action, site = edit.split(":", 1)
        changed[site.split(".")[0]].add(action)
    for ref, operations in changed.items():
        if (operations & {"lost", "common", "value"} and
                result.get("arbitration", {}).get(ref) in {
                    "trimmer marking", "exact ordering code", "literal marking"}):
            reasons.add("unsupported marking change")
    contested = [r for r in changed if r in bill and bill[r]["conflicts"]]
    if contested:
        # A rounded code only clears its own objection after the actual saved
        # state passes an independent rerun. No reconstruction is permitted.
        fresh = audit(pair, bill)
        for ref in contested:
            row = fresh["rows"][ref]
            if (bill[ref]["conflicts"] == ["multiple_mpn"] and
                    fresh["arbitration"].get(ref) == _IDENTITY and
                    row == result["rows"].get(ref) and row["state"] == "matched" and
                    changed[ref] <= {"common", "value", "open"}):
                effective[ref] = dict(bill[ref], conflicts=[])
    reasons.update(rails.passport.untouched(pair, result, effective, edits))
    return reasons
