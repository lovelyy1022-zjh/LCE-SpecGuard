"""Bounded, reversible repair of EAGLE simulation metadata on reconstructed passives only."""
from xml.etree import ElementTree as ET
import re
from passport import anchors, check, gate

FIELDS = {"SPICEMODEL", "SPICEPREFIX", "POPULARITY"}


def declarations(doc, ref):
    p, = [n for n in doc["sch"].findall(".//parts/part") if n.get("name") == ref]
    e, = [n for n in doc["brd"].findall(".//elements/element") if n.get("name") == ref]
    lib, = [n for n in doc["sch"].findall(".//schematic/libraries/library")
            if n.get("name") == p.get("library") and
            (not p.get("library_urn") or n.get("urn") == p.get("library_urn"))]
    ds, = [n for n in lib.findall("devicesets/deviceset") if n.get("name") == p.get("deviceset")]
    dev, = [n for n in ds.findall("devices/device") if n.get("name", "") == p.get("device", "")]
    check(dev.get("package") and dev.get("package") == e.get("package"), "wrong device")
    technologies = dev.findall("technologies/technology")
    attrs = {}
    if technologies:
        tech, = [n for n in technologies if n.get("name", "") == p.get("technology", "")]
        for attr in tech.findall("attribute"):
            key = attr.get("name", "").upper()
            if key.startswith("SPICE") or key == "POPULARITY":
                check(key not in attrs, "duplicate technology fields")
                attrs[key] = attr.get("value", "").strip()
    return attrs, e


def restore(pair, ref, item):
    """Place hidden text at the element origin. Its historic display offset is not inferred."""
    doc = anchors.parse_pair(pair)
    defaults, elem = declarations(doc, ref)
    supplied = {n: v for n, v in item.get("attrs", {}).items() if (n.startswith("SPICE") or n == "POPULARITY") and v}
    if not supplied and not defaults:
        return pair, "none"
    if (item["dnp"] or item["conflicts"] or not supplied or defaults != supplied or
            not set(defaults) <= FIELDS or supplied.get("SPICEPREFIX", ref[0]) != ref[0] or
            ("SPICEMODEL" in supplied and "SPICEPREFIX" not in supplied) or
            ("POPULARITY" in supplied and not re.fullmatch(r"\d{1,6}", supplied["POPULARITY"])) or
            any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_+.-]{0,47}", v) for v in supplied.values())):
        return pair, "unconfirmed"
    if any(n.get("name", "").upper() in FIELDS for n in elem.findall("attribute")):
        return pair, "occupied"
    for field, value in sorted(supplied.items()):
        ET.SubElement(elem, "attribute", name=field, value=value, x=elem.attrib["x"],
                      y=elem.attrib["y"], layer="27", size="1.778", display="off")
    updated = gate.serial(doc)
    check(validate(pair, updated, ref, item), "attribute validation")
    return updated, "semantic"


def validate(before, after, ref, item):
    """Recheck scalar fields and undo just their nodes. No schematic or other XML edits."""
    a, z = anchors.parse_pair(before), anchors.parse_pair(after)
    if before["sch"] != after["sch"] or gate.serial(z) != after:
        return False
    defaults, element = declarations(z, ref)
    if not defaults or not set(defaults) <= FIELDS or defaults.get("SPICEPREFIX", ref[0]) != ref[0]:
        return False
    for name, value in defaults.items():
        nodes = [p for p in element.findall("attribute") if p.get("name") == name]
        if len(nodes) != 1 or value != item.get("attrs", {}).get(name):
            return False
        node, = nodes
        if (len(node) or node.text or node.tail or node.attrib != dict(
                name=name, value=value, display="off", size="1.778", layer="27",
                x=element.get("x"), y=element.get("y"))):
            return False
        element.remove(node)
    return ET.tostring(a["brd"]) == ET.tostring(z["brd"])
