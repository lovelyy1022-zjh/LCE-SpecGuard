"""Narrow post-run package witnesses. No value or electrical authorization.

The observed 0603 land patterns are explicit (imperial chip, mm geometry).
A name, an MPN, or pitch alone cannot identify a package.
"""
from math import isfinite
import re

# kind, deviceset, device, footprint -> pitch, axial land length, transverse width
_LANDS = {
    ("R", "RES-0603", "", "RES-0603"): (1.70, 1.10, 1.00),
    ("C", "CAP", "0603-CAP", "0603-CAP"): (1.70, 1.10, 1.00),
    ("C", "CAP_CERAMIC", "", "0603-MINI-CAP"): (1.50, .90, .90),
    ("R", "RESISTOR", "0603MINI", "0603-MINI"): (1.50, .90, .90),
}
_AXIAL = ("R", "R-EU_", "0207/10", "0207/10")
_ERRORS = (KeyError, TypeError, ValueError, AttributeError, ArithmeticError)


def _one(nodes, name):
    node, = [x for x in nodes if x.get("name", "") == name]
    return node


def _turn(node):
    m = re.fullmatch(r"S?(M?)R(0|90|180|270)(?:\.0+)?", node.get("rot", "R0"))
    if not m:
        raise ValueError("unsupported placement")
    return bool(m[1]), int(m[2])


def _equal(node, field, wanted):
    return abs(float(node.attrib[field]) - wanted) < 1e-6


def _binding(doc, ref):
    if not re.fullmatch(r"[RC][0-9]+[A-Za-z]?", ref):
        return
    sch, brd = doc["sch"], doc["brd"]
    part = _one(sch.findall(".//parts/part"), ref)
    elem = _one(brd.findall(".//elements/element"), ref)
    if any(part.get(k) != elem.get(k) for k in (
            "library", "library_urn", "package3d_urn", "override_package_urn",
            "override_package3d_urn", "override_locally_modified")):
        return
    name = part.attrib["library"]
    a = _one(sch.findall(".//schematic/libraries/library"), name)
    b = _one(brd.findall(".//board/libraries/library"), name)
    if not name or any(lib.get("urn") != part.get("library_urn") for lib in (a, b)):
        return
    model = ref[0], part.attrib["deviceset"], part.get("device", ""), elem.attrib["package"]
    if model not in _LANDS and model != _AXIAL:
        return
    ds = _one(a.findall("devicesets/deviceset"), model[1])
    gate, = ds.findall("gates/gate")
    dev = _one(ds.findall("devices/device"), model[2])
    instance, = [n for n in sch.findall(".//instances/instance") if n.get("part") == ref]
    symbol = _one(a.findall("symbols/symbol"), gate.attrib["symbol"])
    links = dev.findall("connects/connect")
    pins = symbol.findall("pin")
    if (ds.get("prefix") != ref[0] or dev.get("package") != model[3]
            or instance.get("gate") != gate.attrib["name"] or len(links) != 2 or len(pins) != 2
            or any(n.get("direction") != "pas" for n in pins)
            or {n.get("name") for n in pins} != {"1", "2"}
            or {(n.get("gate"), n.get("pin"), n.get("pad")) for n in links} !=
               {(gate.get("name"), i, i) for i in ("1", "2")}):
        return
    _turn(instance)
    _turn(elem)
    if not all(isfinite(float(n.attrib[k])) for n in (instance, elem) for k in ("x", "y")):
        return
    pkg = _one(b.findall("packages/package"), model[3])
    tag = "pad" if model == _AXIAL else "smd"
    pads = pkg.findall(tag)
    if len(pads) != 2 or any(n.tag in {"smd", "pad", "via", "hole", "polygon"} - {tag}
                             or (n.tag != tag and n.get("layer") in {"1", "16"}) for n in pkg):
        return
    pitch, length, width = _LANDS.get(model, (10.16, None, None))
    for i, sign in (("1", -1), ("2", 1)):
        pad = _one(pads, i)
        if (not _equal(pad, "x", sign*pitch/2) or not _equal(pad, "y", 0)
                or _turn(pad) not in ((False, 0), (False, 180))):
            return
        if tag == "smd":
            if (pad.get("layer") != "1" or not _equal(pad, "dx", length) or
                    not _equal(pad, "dy", width) or pad.get("roundness", "0") != "0"):
                return
        elif (pad.get("shape") != "octagon" or not _equal(pad, "drill", .8128)
              or "diameter" in pad.attrib or "layer" in pad.attrib):
            return
    return model


def chip(doc, ref, size):
    """Identify the audited imperial case using both native documents."""
    try:
        return size == "0603" and _binding(doc, ref) in _LANDS
    except _ERRORS:
        return False


def compatible(doc, ref, item):
    """Check package evidence only. Other BOM and circuit vetoes still apply."""
    try:
        if (not item or item.get("dnp") or item.get("conflicts") or item.get("trimmer")
                or item.get("role", "passive") != "passive"):
            return False
        model = _binding(doc, ref)
        if not model:
            return False
        device = (item.get("device") or "").strip().upper()
        if device and device != (model[1]+model[2]).upper():
            return False
        package = item["package"].strip().upper()
        if model == _AXIAL:
            return bool(re.fullmatch(r"AXIAL\s+0207\s*,\s*P\s*=\s*10\.16\s*MM", package))
        return package in {"0603", ref[0]+"0603", model[3]}
    except _ERRORS:
        return False
