"""Unrouted, one-pad supply annotations. Never infer a conductive or powered path."""
import re

import rail_audit as rails
from proof09.evidence.evidence_proof import audit as manufacturing_audit


def library(root, node):
    libs = root.findall(".//libraries/library")
    urn = node.get("library_urn")
    if not urn:
        lib = rails.named(libs, node.attrib["library"])
        return lib if not lib.get("urn") else None
    if not re.fullmatch(r"urn:adsk\.eagle:library:\d+(?:/\d+)?", urn):
        return None
    lib = rails.single(x for x in libs if x.get("urn") == urn)
    if node.get("library") in {urn, lib.get("name")}:
        return lib


def isolated(doc, p, e, pad, net):
    """A library pwr pin plus a unique empty board signal with exactly the pin's name."""
    ref = p.attrib["name"]
    if (ref != e.get("name") or re.fullmatch(r"[RC]\d+[a-zA-Z]?", ref) or
            p.get("library_urn") != e.get("library_urn") or not net or
            not re.fullmatch(r"(?:VBUS|VCC|VDD|GND|VSS)(?:[_-][A-Z0-9_]+)?", net)
            or not rails.empty_rail(doc, ref, pad, net)):
        return False
    sch, brd = library(doc["sch"], p), library(doc["brd"], e)
    if sch is None or brd is None or sch.get("name") != brd.get("name"):
        return False
    ds = rails.named(sch.findall("devicesets/deviceset"), p.attrib["deviceset"])
    device = rails.named(ds.findall("devices/device"), p.get("device", ""))
    package = rails.named(brd.findall("packages/package"), e.attrib["package"])
    rails.named(package.findall("smd")+package.findall("pad"), pad)
    if device.get("package") != e.get("package"):
        return False
    mapping = device.findall("connects/connect")
    edge = rails.single(c for c in mapping if pad in c.get("pad", "").split())
    if edge.get("pad") != pad or edge.get("pin") != net:
        return False
    gate = edge.attrib["gate"]
    if sum(c.get("gate") == gate and c.get("pin") == net for c in mapping) != 1:
        return False
    symbol = rails.named(ds.findall("gates/gate"), gate).attrib["symbol"]
    part = rails.named(sch.findall("symbols/symbol"), symbol)
    pin = rails.named(part.findall("pin"), net)
    return pin.get("direction") == "pwr" and not any(
        a.get("part") == ref and a.get("gate") == gate and a.get("pin") == net
        for a in doc["sch"].findall(".//pinref"))


def audit(pair, bill):
    out = manufacturing_audit(pair, bill)
    out["annotations"] = []
    if not out["bad"]:
        return out
    doc = rails.anchors.parse_pair(pair)
    if doc["sch"].find(".//modules/module") is not None:
        return out
    parts, elements, _, expected, actual, _ = rails.anchors.connectivity(rails.anchors.electrical_data(doc))
    extra = {(r, p): n for r,p,n in out["implicit"]}
    # Establish each annotation even before unrelated opens have been fixed.
    # Do not clear a reference if another pad on the same device is disputed.
    disputed = set()
    for ref, pad in sorted(actual.keys() | expected.keys()):
        observed = [n for n, _ in actual.get((ref,pad), ())]
        if (ref,pad) in expected or (ref,pad) in extra:
            if observed != [expected.get((ref,pad), extra.get((ref,pad)))]:
                disputed.add(ref)
            continue
        try:
            if len(observed) == 1 and isolated(doc, parts[ref], elements[ref], pad, observed[0]):
                extra[ref,pad] = observed[0]
                continue
        except (ValueError, LookupError, TypeError, AttributeError, StopIteration):
            pass
        disputed.add(ref)
    added = sorted([r, p, n] for (r,p),n in extra.items() if r not in disputed
                   and [r, p, n] not in out["implicit"])
    remaining = set(out["bad"]) - {r for r, _, _ in added}
    if added:
        out.update(implicit=sorted(out["implicit"]+added), annotations=added, bad=sorted(remaining))
        if not remaining and not disputed:
            out["holds"] = [reason for reason in out["holds"] if reason != "pin disagreement"]
    return out


def witnesses(doc, expected, actual, implicit, excluded):
    """Recover independent, nonedited net anchors for each inferred terminal."""
    proof = {}
    for ref, pad, rail in implicit:
        if (ref in excluded or (ref, pad) in expected or
                [s for s, _ in actual.get((ref, pad), ())] != [rail]):
            return None
        if rails.empty_rail(doc, ref, pad, rail):
            proof[ref, pad, rail] = ()
            continue
        anchors = sorted(key for key, name in expected.items()
                         if name == rail and key[0] != ref and key[0] not in excluded and
                         [s for s, _ in actual.get(key, ())] == [rail])
        if len({r for r, _ in anchors}) < 2:
            return None
        proof[ref, pad, rail] = tuple(anchors)
    return proof


def independent(start, end, implicit, edits):
    """A reconstruction must never supply its own evidence for a hidden power pin."""
    excluded = {action.partition(":")[2].partition(".")[0] for action in edits}
    bindings = []
    for pair in (start, end):
        doc = rails.anchors.parse_pair(pair)
        _, _, _, expected, actual, _ = rails.anchors.connectivity(rails.anchors.electrical_data(doc))
        bindings.append(witnesses(doc, expected, actual, implicit, excluded))
    return bool(bindings[0] and bindings[0] == bindings[1])
