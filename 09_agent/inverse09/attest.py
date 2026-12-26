"""Read-back verification of localized EAGLE edits, without a reference design.

Only touched R/C sites are electrically validated. Compare all other XML against
the damaged input after undoing the allowed nodes on a private parsed copy.
"""
from fractions import Fraction
import math
import re
from xml.etree import ElementTree as ET


def quantity(text, kind):
    if not text or len(text) > 64:
        return None
    raw = text.strip().replace("µ", "u").replace("μ", "u")
    if kind == "R":
        raw = re.sub(r"(?:ohms?|Ω)$", "", raw, flags=re.I)
        exponents = {"":0, "r":0, "R":0, "K":3, "k":3, "M":6, "m":-3}
    else:
        exponents = {"p":-12, "P":-12, "n":-9, "N":-9, "U":-6, "u":-6, "m":-3}
        if raw.endswith(("f", "F")):
            raw = raw[:-1]
            exponents[""] = 0
    match = re.fullmatch(r"(\d+(?:\.\d*)?|\.\d+) *([a-zA-Z]?)(\d*)", raw.strip())
    if not match or match[2] not in exponents or (match[3] and ("." in match[1] or not match[2])):
        return None
    base = match[1] + ("." + match[3] if match[3] else "")
    return Fraction(base) * Fraction(10) ** exponents[match[2]]


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def one(items):
    nodes = list(items)
    need(len(nodes) == 1, "missing or ambiguous object")
    return nodes[0]


def named(parent, path, name, key="name"):
    return one(node for node in parent.findall(path) if node.get(key, "") == name)


def parse(pair):
    need(set(pair) == {"sch", "brd"}, "incomplete pair")
    roots = {}
    for key, section in (("sch", "schematic"), ("brd", "board")):
        raw = pair[key]
        need(isinstance(raw, bytes) and b"<!ENTITY" not in raw and b"\x00" not in raw,
             "unsupported XML")
        root = ET.fromstring(raw)
        need(root.tag == "eagle", "invalid root")
        one(root.findall("drawing/" + section))
        roots[key] = root
    return roots


def signature(node):
    # EAGLE uses whitespace for indentation and meaningful text inside labels.
    def content(text):
        return text if text and text.strip() else ""
    return (node.tag, node.attrib, content(node.text), content(node.tail),
            [signature(x) for x in node])


def leaf(node, fields):
    need(not len(node) and not (node.text or "").strip() and not (node.tail or "").strip()
         and node.attrib.keys() <= set(fields.split()), "unexpected inserted data")


def fixed(kind, ds):
    pattern = (r"(\d+(?:\.\d+)?[kKM]?)(?:OHM|Ohm|ohm)" if kind == "R"
               else r"(\d+(?:\.\d+)?[pPnuNUµμ][Ff])")
    match = re.match(pattern, ds)
    return quantity(match[1], kind) if match else None


def library(section, node):
    urn = node.get("library_urn")
    return one(x for x in section.findall("libraries/library")
               if x.get("name") == node.attrib["library"] and (not urn or x.get("urn") == urn))


def site(doc, ref):
    s = doc["sch"].find("drawing/schematic")
    b = doc["brd"].find("drawing/board")
    p = named(s, "parts/part", ref)
    e = named(b, "elements/element", ref)
    inst = named(s, "sheets/sheet/instances/instance", ref, "part")
    q = quantity(p.get("value"), ref[0])
    need(q is not None and q == quantity(e.get("value"), ref[0]) and (q > 0 or ref[0] == "R"),
         "inconsistent or unsupported value")
    expected = fixed(ref[0], p.attrib["deviceset"])
    need(expected is None or expected == q, "fixed device conflict")
    sl, bl = library(s, p), library(b, e)
    need(sl.attrib["name"] == bl.attrib["name"] and sl.get("urn") == bl.get("urn"),
         "library mismatch")
    ds = named(sl, "devicesets/deviceset", p.attrib["deviceset"])
    gate = one(ds.findall("gates/gate"))
    dev = named(ds, "devices/device", p.get("device", ""))
    need(ds.get("prefix", ref[0]) == ref[0] and gate.attrib["name"] == inst.attrib["gate"]
         and dev.attrib["package"] == e.attrib["package"], "gate or package mismatch")
    sym = named(sl, "symbols/symbol", gate.attrib["symbol"])
    pkg = named(bl, "packages/package", e.attrib["package"])
    pins = sym.findall("pin")
    pads = [pad for pad in pkg if pad.tag in ("pad", "smd")]
    links = dev.findall("connects/connect")
    mapping = {x.attrib["pin"]: x.attrib["pad"] for x in links if x.get("gate") == inst.get("gate")}
    need(len(pins) == len(pads) == len(links) == len(mapping) == len(set(mapping.values())) == 2
         and {x.attrib["name"] for x in pins} == mapping.keys()
         and {x.attrib["name"] for x in pads} == set(mapping.values()), "uncertain pin map")
    logical = [(net.attrib["name"], seg, x) for net in s.findall("sheets/sheet/nets/net")
               for seg in net.findall("segment") for x in seg.findall("pinref") if x.get("part") == ref]
    contacts = [(net, x) for net in b.findall("signals/signal")
                for x in net.findall("contactref") if x.get("element") == ref]
    pcb = {x.attrib["pad"]: net.attrib["name"] for net, x in contacts}
    need(len(logical) == len(contacts) == len(pcb) == len(set(pcb.values())) == 2
         and all(pcb.values()) and {x.attrib["pin"] for _, _, x in logical} == mapping.keys()
         and all(x.attrib["gate"] == inst.get("gate") and pcb[mapping[x.attrib["pin"]]] == net
                 for net, _, x in logical), "terminal mismatch")
    return p, e, inst, logical, contacts, pins, pads


def on_end(owner, terminal, net, layer=None):
    rot = owner.get("rot", "R0")
    need(re.fullmatch(r"M?R(?:0|90|180|270)", rot), "invalid placement")
    x, y = (float(terminal.attrib[k]) for k in "xy")
    for _ in range(int(rot.split("R")[1]) // 90):
        x, y = -y, x
    point = float(owner.attrib["x"]) + (-x if rot.startswith("M") else x), float(owner.attrib["y"]) + y
    need(any(math.dist(point, [float(w.attrib[k+i]) for k in "xy"]) <= .00021
             for w in net.findall("wire") if layer is None or w.get("layer") == layer
             for i in "12"), "rebuild off wire endpoint")


def remove_added(doc, ref):
    p, e, inst, logical, contacts, pins, pads = site(doc, ref)
    leaf(p, "name library library_urn deviceset device value")
    leaf(e, "name library library_urn package value x y rot")
    leaf(inst, "part gate x y rot")
    for _, seg, pin in logical:
        leaf(pin, "part gate pin")
        on_end(inst, one(x for x in pins if x.get("name") == pin.get("pin")), seg)
        seg.remove(pin)
    for net, contact in contacts:
        leaf(contact, "element pad")
        pad = one(x for x in pads if x.get("name") == contact.get("pad"))
        layer = "16" if "M" in e.get("rot", "") else "1"
        need(pad.tag == "smd" and pad.get("layer") == "1", "unsupported new pad")
        on_end(e, pad, net, layer)
        net.remove(contact)
    doc["sch"].find("drawing/schematic/parts").remove(p)
    doc["brd"].find("drawing/board/elements").remove(e)
    one(doc["sch"].findall("drawing/schematic/sheets/sheet/instances")).remove(inst)


def check_pair(before: dict[str, bytes], after: dict[str, bytes],
               changes: dict[str, str | None], added: str | None) -> dict:
    """Verify saved files independently. None grants no permission to edit."""
    try:
        old, new = parse(before), parse(after)
        if added is not None:
            need(re.fullmatch(r"[RC]\d+", added), "invalid addition")
            remove_added(new, added)
        sites = {}
        changed = set()
        for key, target in changes.items():
            if target is None:
                continue
            kind, where = key.split(":", 1)
            ref, sep, pad = where.partition(".")
            need(ref != added and re.fullmatch(r"[RC]\d+[A-Za-z]?", ref)
                 and isinstance(target, str) and target, "invalid change")
            if ref not in sites:
                sites[ref] = site(new, ref)
            part, elem, _, _, contacts, _, _ = sites[ref]
            if kind == "open":
                need(sep and pad, "missing pad")
                signal, contact = one((n, c) for n, c in contacts
                                      if n.get("name") == target and c.get("pad") == pad)
                leaf(contact, "element pad")
                signal.remove(contact)
            else:
                need(kind in {"value", "common"} and not sep and ref not in changed,
                     "unsupported or overlapping changes")
                changed.add(ref)
                for ext, path, obj in (("brd", "drawing/board/elements/element", elem),
                                       ("sch", "drawing/schematic/parts/part", part)):
                    if ext == "sch" and kind == "value":
                        continue
                    prior = named(old[ext], path, ref)
                    need(obj.get("value") == target, "saved value differs from request")
                    if "value" in prior.attrib:
                        obj.set("value", prior.get("value"))
                    else:
                        del obj.attrib["value"]
        need(all(signature(old[k]) == signature(new[k]) for k in old), "unselected XML changed")
        return {"ok": True, "reason": ""}
    except (ValueError, TypeError, ArithmeticError, LookupError, ET.ParseError,
            RecursionError, AttributeError) as exc:
        return {"ok": False, "reason": str(exc) if type(exc) == ValueError else "invalid XML pair"}
