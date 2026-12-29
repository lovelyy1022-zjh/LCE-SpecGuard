"""Evidence local to the two EAGLE files and the bound manufacturing manifest."""
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"advance09"), str(HERE.parents[1]/"scripts")]
import passport
from passport import check, anchors
from advance09.assembly import bom
from position_scan import numeric, package, marked
from power_advance09 import named, single


def bound_pin(doc, part, element, pad, rail):
    """Require a bijective library mapping, a named rail and no explicit pin override."""
    if not re.fullmatch(r"(?:GND|VCC|VDD|VSS|\+[1-9][0-9]?V[0-9]?)", rail):
        return False
    if part.get("library") != element.get("library") or part.get("library_urn") != element.get("library_urn"):
        return False
    ref = part.attrib["name"]
    if ref != element.get("name") or re.fullmatch(r"[RC]\d+[a-zA-Z]?", ref):
        return False
    sch = doc["sch"]
    lib = named(sch.findall(".//schematic/libraries/library"), part.attrib["library"])
    if part.get("library_urn") and part.get("library_urn") != lib.get("urn"):
        return False
    ds = named(lib.findall("devicesets/deviceset"), part.attrib["deviceset"])
    dev = named(ds.findall("devices/device"), part.get("device", ""))
    if dev.get("package") != element.attrib["package"]:
        return False
    connections = dev.findall("connects/connect")
    link = single(x for x in connections if pad in x.get("pad", "").split())
    g, name = link.attrib["gate"], link.attrib["pin"]
    if link.get("pad") != pad or name != rail or sum(
            x.get("gate") == g and x.get("pin") == name for x in connections) != 1:
        return False
    unit = named(ds.findall("gates/gate"), g)
    symbol = named(lib.findall("symbols/symbol"), unit.attrib["symbol"])
    terminal = named(symbol.findall("pin"), name)
    if terminal.get("direction") != "pwr":
        return False
    if any(n.get("part") == ref and n.get("gate") == g and n.get("pin") == name
           for n in sch.findall(".//pinref")):
        return False
    return True


def empty_rail(doc, ref, pad, rail):
    """Netlist annotation only. It is not evidence that this supply is actually powered."""
    if any(n.get("name", "").upper() == rail for n in doc["sch"].findall(".//net")):
        return False
    signals = [s for s in doc["brd"].findall(".//signals/signal") if s.get("name", "").upper() == rail]
    if len(signals) != 1 or signals[0].get("name") != rail:
        return False
    signal, = signals
    return (len(signal) == 1 and signal[0].tag == "contactref" and
            signal[0].attrib == {"element": ref, "pad": pad} and not len(signal[0]))


def inferred(doc, parts, elements, expected, actual):
    if doc["sch"].find(".//modules/module") is not None:
        return {}
    proof = {}
    explicit = defaultdict(set)
    for key, net in expected.items():
        if net and [n for n, _ in actual.get(key, ())] == [net]:
            explicit[net].add(key[0])
    for (ref, pad), contacts in actual.items():
        if (ref, pad) in expected or len(contacts) != 1:
            continue
        rail = contacts[0][0]
        try:
            if not (explicit[rail] - {ref}) and not empty_rail(doc, ref, pad, rail):
                continue
            p, e = parts[ref], elements[ref]
            if not bound_pin(doc, p, e, pad, rail):
                continue
            lib = named(doc["brd"].findall(".//board/libraries/library"), e.get("library"))
            if e.get("library_urn") and lib.get("urn") != e.get("library_urn"):
                continue
            pkg = named(lib.findall("packages/package"), e.get("package"))
            named(pkg.findall("pad") + pkg.findall("smd"), pad)
            proof[(ref, pad)] = rail
        except (LookupError, ValueError, AttributeError, TypeError):
            continue
    return proof


def load(raw):
    records = bom.load(raw)
    for ref, row in records.items():
        if row["q"] is not None or row["dnp"] or row["conflicts"] or row.get("role") != "passive":
            continue
        # Package numbers are not multipliers. They must independently match the footprint field.
        m = re.fullmatch(r"(\S+)\s+((?:R|C)?(?:0201|0402|0603|0805|1206|1210))", row["label"].strip())
        if m and package(m[2], row["package"]) and not (m[2][0] in "RC" and ref[0] != m[2][0]):
            q = numeric(m[1], ref[0])
            if q and q == bom.rated(ref[0], m[1])[0]:
                row["q"] = q
                row["separatePackage"] = True
    return records


def family(part, element, item):
    if not item or item["conflicts"] or item["dnp"] or not item["q"] or not item["package"]:
        return
    if not package(item["package"], element.get("package", "")):
        return
    return (part.get("name", "")[:1], part.get("library"), part.get("library_urn"),
            part.get("deviceset"), part.get("device", ""), part.get("technology", ""),
            element.get("library"), element.get("package"))


def editable(doc, signature):
    try:
        kind, lib, urn, model, device, tech, physical, size = signature
        if not lib or physical != lib or kind not in ("R", "C"):
            return False
        library = named(doc["sch"].findall(".//schematic/libraries/library"), lib)
        if urn and urn != library.get("urn"):
            return False
        ds = named(library.findall("devicesets/deviceset"), model)
        item = named(ds.findall("devices/device"), device)
        return (ds.get("uservalue") == "yes" and ds.get("prefix") == kind and
                item.get("package") == size and not any(
                    a.get("name", "").upper() in ("VALUE", "RESISTANCE", "CAPACITANCE", "MPN")
                    for a in item.findall(".//attribute")))
    except (ValueError, TypeError, KeyError):
        return False


def audit(pair, bill):
    out = passport.inspect(pair, bill)
    doc = anchors.parse_pair(pair)
    parts, elements, _, want, actual, _ = anchors.connectivity(anchors.electrical_data(doc))
    proof = inferred(doc, parts, elements, want, actual) if out["bad"] else {}
    covered = {**want, **proof}
    pins = defaultdict(dict)
    issues, nets = set(), set()
    for key in set(covered) | set(actual):
        r, pad = key
        desired = covered.get(key)
        observed = [n for n, _ in actual.get(key, ())]
        if desired and observed == [desired]:
            pins[r][pad] = desired
        else:
            issues.add(r)
            nets.update(n for n in [desired, *observed] if n)
    out["implicit"] = sorted([r, p, rail] for (r, p), rail in proof.items())
    out["bad"] = sorted(issues)
    rows = out["rows"]
    cohorts = defaultdict(dict)
    for r in parts.keys() & elements.keys() & bill.keys():
        if not re.fullmatch(r"[RC]\d+[A-Za-z]?", r):
            continue
        signature = family(parts[r], elements[r], bill[r])
        if signature:
            cohorts[signature][r] = bill[r]["q"]
    for ref, row in rows.items():
        if ref not in parts or ref not in elements or row["state"] == "other":
            continue
        row["isolated"] = ref in issues or bool(set(pins[ref].values()) & nets)
        p, e, item = parts[ref], elements[ref], bill.get(ref)
        if not item or not item["q"] or item["conflicts"] or item["dnp"]:
            continue
        if len(pins[ref]) != 2 or len(set(pins[ref].values())) != 2 or row["isolated"]:
            continue
        q = item["q"]
        if row["barriers"] == ["nominals disagree"] and set(row["evidence"]) == {"library", "bom"}:
            signature = family(p, e, item)
            peers = {v for k, v in cohorts.get(signature, {}).items() if k != ref}
            if len(peers) >= 2 and editable(doc, signature):
                row["variableLibrary"] = row["evidence"].pop("library")
                row["barriers"] = []
        if row["barriers"] or row["evidence"].get("bom") != q:
            continue
        x, y = [n.get("value", "").strip() for n in (p, e)]
        if item.get("separatePackage") and x == y == item["label"].strip():
            row.update(state="matched", verifiedLiteral="package")
            out["literal"][ref] = "package"
        left, right = numeric(x, ref[0]), numeric(y, ref[0])
        if left is None or right is None or set(row["evidence"].values()) != {q}:
            continue
        if left == right == q:
            row.update(state="matched")
        elif left == right:
            target = marked(Fraction(str(q)), ref[0])
            if q > 0 and numeric(target, ref[0]) == q:
                row.update(state="mismatch", alarm="common:"+ref, target=target)
        elif left == q:
            row.update(state="split", alarm="value:"+ref, target=x)
        elif "variableLibrary" in row:
            row.update(state="split", alarm="value:"+ref)
    totals = Counter(v["state"] for v in rows.values())
    holds = {k for k in totals if k not in ("matched", "other", "dnp", "absent")}
    if issues:
        holds.add("pin disagreement")
    if "unresolved BOM population" in out["holds"]:
        holds.add("unresolved BOM population")
    out.update(counts=dict(totals), holds=sorted(holds))
    for row in rows.values():
        if row.get("alarm"):
            if row["alarm"] not in out["alerts"]:
                out["alerts"].append(row["alarm"])
            if row.get("target"):
                out["values"][row["alarm"]] = row["target"]
    out["alerts"].sort()
    return out
