"""Reconcile unchanged passive labels. No mutation or target inference from display text."""
import re

from position_scan import numeric
from rail_audit import anchors, bom


def resistance(text, trimmer=False):
    # Unicode ohm sign and capital omega are equivalent for this unit only.
    label = text.strip().replace("Ω", "Ω")
    match = re.fullmatch(r"([bB]?)([0-9]+(?:\.[0-9]+)?[kKM]?)(?:Ω)?", label)
    if not match or (match[1] and not trimmer):
        return None
    q = numeric(match[2], "R")
    return q if q and q > 0 else None


def device_columns(raw, ref, code):
    # Only discharge a misleading TYPE field with explicit construction metadata.
    fields, rows = bom.prior._parse(raw)
    names = bom._headers(raw,fields)
    line, = [r for r in rows if ref in bom.prior._names(r[fields.index("ref")])]
    cols = [(name, x) for name, key, x in zip(names,fields,line) if key == "device"]
    return (sorted(cols) == [("DEVICE",code), ("TYPE","Lead Sealed")] and
            line[names.index("SUB-CATEGORY")].upper() == "TRIMPOT" and
            line[names.index("MPN")] == code)


def matched(doc, parts, elements, expected, actual, ref, row, item, raw):
    if not re.fullmatch(r"R[0-9]+[A-Z]?", ref) or not item or item["dnp"] or row.get("alarm"):
        return False
    part, element = parts[ref], elements[ref]
    trimmer = item["role"] == "trimmer"
    q = resistance(item["label"], trimmer)
    label = item["label"].strip().replace("Ω","Ω")
    if (not q or any(n.get("value","").strip().replace("Ω","Ω") != label for n in (part,element))
            or any(v != q for v in row["evidence"].values()) or item["q"] not in (None,q)):
        return False
    if not item["package"] or item["package"] != element.get("package"):
        return False
    if part.get("library") != element.get("library") or part.get("library_urn") != element.get("library_urn"):
        return False
    lib, = [n for n in doc["sch"].findall(".//libraries/library") if n.get("name") == part.get("library")]
    board, = [n for n in doc["brd"].findall(".//libraries/library") if n.get("name") == element.get("library")]
    if lib.get("urn") != board.get("urn") or part.get("library_urn") != lib.get("urn"):
        return False
    ds, = [n for n in lib.findall("devicesets/deviceset") if n.get("name") == part.get("deviceset")]
    device, = [n for n in ds.findall("devices/device") if n.get("name","") == part.get("device","")]
    code = ds.attrib["name"]+device.get("name","")
    if ds.get("prefix") != "R" or device.get("package") != element.get("package"):
        return False
    pads = {p:n for (r,p),n in expected.items() if r == ref}
    physical = {p:[n for n,_ in nets] for (r,p),nets in actual.items() if r == ref}
    links = device.findall("connects/connect")
    if (not all(pads.values()) or len(set(pads.values())) < 2 or
            len(pads) != (3 if trimmer else 2) or len(links) != len(pads)
            or {a.attrib["pad"] for a in links} != set(pads)
            or physical != {k:[v] for k,v in pads.items()}):
        return False
    if not trimmer and (item["role"] != "passive" or not item["q"] or row["state"] != "unreadable"):
        return False
    if item["conflicts"] or row["barriers"]:
        if not (trimmer and item["conflicts"] == ["ambiguous_device"] and row["barriers"] == ["BOM conflict"]
                and code == item["mpn"] and device_columns(raw,ref,code)):
            return False
        tech, = [t for t in device.findall("technologies/technology")
                 if t.get("name","") == part.get("technology","")]
        if [t.get("value") for t in tech.findall("attribute") if t.get("name") == "MPN"] != [code]:
            return False
    elif item["device"] != code:
        return False
    return "trimmer" if trimmer else "ohm symbol"


def resolve(pair, raw, bill, state, changed):
    """Return the exact unresolved references still lacking a witness for each hold."""
    doc = anchors.parse_pair(pair)
    _,_,_,expected,actual,_ = anchors.connectivity(anchors.electrical_data(doc))
    p = {x.attrib["name"]:x for x in doc["sch"].findall(".//parts/part")}
    e = {x.attrib["name"]:x for x in doc["brd"].findall(".//elements/element")}
    remaining, proof = set(), {}
    for ref, row in state["rows"].items():
        category = row["state"]
        if category not in ("conflict","unreadable","unknown"):
            continue
        verdict = False
        if ref not in changed and ref not in state["bad"]:
            try:
                verdict = matched(doc,p,e,expected,actual,ref,row,bill.get(ref),raw)
            except (ValueError, KeyError, IndexError, TypeError, ArithmeticError, AttributeError):
                pass
        if verdict:
            proof[ref] = verdict
        else:
            remaining.add(category)
    return remaining, proof
