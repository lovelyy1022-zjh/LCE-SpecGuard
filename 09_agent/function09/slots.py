"""Locate unoccupied symbol and footprint spans without requiring a repeated channel."""
from collections import Counter, defaultdict
from itertools import product
import math
import re
import xml.etree.ElementTree as ET

from modules import compare, number
from recover import connectivity, library
from residual import xy, point, pose, geometry, endpoints
from eagle_spice import quantity


def vacant(doc):
    sch, copper = endpoints(doc)
    parts, elements, nets, *_ = connectivity(doc)
    libs = {lib.get("name"): lib for lib in doc["sch"].findall(".//schematic/libraries/library")}
    for sym in doc["sch"].findall(".//instances/instance"):
        part = parts[sym.get("part")]
        lib = libs[part.get("library")]
        ds = next(d for d in lib.findall("./devicesets/deviceset") if d.get("name") == part.get("deviceset"))
        gate = next(g for g in ds.findall("./gates/gate") if g.get("name") == sym.get("gate"))
        shape = next(s for s in lib.findall("./symbols/symbol") if s.get("name") == gate.get("symbol"))
        for pin in shape.findall("pin"):
            sch.pop(pose(xy(pin), sym, xy(sym)), None)
    for net in doc["sch"].findall(".//nets/net"):
        for tag in net.findall(".//label") + net.findall(".//junction"):
            sch.pop(point(*xy(tag)), None)
    packages = defaultdict(list)
    for lib in doc["brd"].findall(".//board/libraries/library"):
        for pkg in lib.findall("./packages/package"):
            packages[lib.get("name"), pkg.get("name")].append(pkg)
    for e in elements.values():
        for pkg in packages[e.get("library"), e.get("package")]:
            for pad in pkg.findall("smd") + pkg.findall("pad"):
                copper.pop(pose(xy(pad), e, xy(e)), None)
    for net in nets.values():
        for via in net.findall("via"):
            copper.pop(point(*xy(via)), None)
    return sch, copper, packages


def templates(doc, packages):
    for lib in doc["sch"].findall(".//schematic/libraries/library"):
        for ds in lib.findall("./devicesets/deviceset"):
            kind = ds.get("prefix")
            gates = ds.findall("./gates/gate")
            if kind not in ("R", "C") or len(gates) != 1 or "POL" in ds.get("name", "").upper():
                continue
            for device in ds.findall("./devices/device"):
                # Only unpolarised two-contact SMDs in matching board and schematic libraries.
                package = device.get("package")
                name = lib.get("name")
                if not package or not packages.get((name, package)):
                    continue
                part = ET.Element("part", library=name, deviceset=ds.get("name"), device=device.get("name"))
                inst = ET.Element("instance", gate=gates[0].get("name"))
                elem = ET.Element("element", library=name, package=package)
                links = geometry(doc, part, inst, elem)
                if (len(links) == 2 and len({x[1] for x in links}) == 2 and
                        all(x[0] not in ("+", "-", "POS", "NEG") for x in links)):
                    yield kind, part, inst, elem, links


def alternatives(ends, offsets):
    for angle in (0, 90, 180, 270):
        rot = "R" + str(angle)
        a, b = [pose(x, {"rot":rot}, (0, 0)) for x in offsets]
        for x, first in ends.items():
            origin = point(x[0]-a[0], x[1]-a[1])
            y = point(origin[0]+b[0], origin[1]+b[1])
            if y in ends and x != y:
                yield origin, rot, first, ends[y]


def reference(kind, names):
    numbers = sorted(int(r[1:]) for r in names if re.fullmatch(kind+"[1-9][0-9]{0,4}", r))
    if not numbers:
        return kind+"1", "provisional"
    gaps = set(range(1, max(numbers)+1)) - set(numbers)
    if len(gaps) > 1:
        return None, "ambiguous"
    if gaps:
        n = min(gaps)
        return kind+str(n), ("gap" if n > 1 else "provisional")
    return kind+str(max(numbers)+1), "provisional"


def place(node, center, rot):
    for key, value in zip("xy", center):
        node.set(key, str(int(value)) if int(value) == value else str(value))
    if rot != "R0":
        node.set("rot", rot)


def locate(doc, info):
    if len(doc["sch"].findall(".//sheets/sheet")) != 1:
        return [], {}
    sch, copper, packages = vacant(doc)
    if len(sch) < 2:
        return [], {}
    parts, elements, *_ = connectivity(doc)
    inst = {s.get("part"):s for s in doc["sch"].findall(".//instances/instance")}
    used = {(p.get("library"), p.get("deviceset")) for p in parts.values()}
    matches = defaultdict(list)
    partial = defaultdict(set)
    for kind, part, sym, elem, links in templates(doc, packages):
        left = list(alternatives(sch, [row[2] for row in links]))
        if not left:
            continue
        # A plane may leave no wire at a pad. Retain a schematic hypothesis only.
        for s, sr, a, b in left:
            if len(a) == len(b) == 1 and a[0][0] != b[0][0]:
                nets = tuple(sorted((a[0][0], b[0][0])))
                if not any(seg.find("pinref") is None or seg.find("label") is None
                           for _, seg in (a[0], b[0])):
                    continue
                if kind == "C" and sr == "R0" and "GND" in nets:
                    partial[kind, s, nets].add(part.get("deviceset"))
        right = list(alternatives(copper, [row[3] for row in links]))
        for (s, sr, a, b), (t, tr, c, d) in product(left, right):
            if len(c) != 1 or len(d) != 1 or c == d or len(a) != 1 or len(b) != 1:
                continue
            if a[0][0] not in c or b[0][0] not in d:
                continue
            if kind == "C" and ("GND" in (a[0][0], b[0][0])) and sr in ("R180", "R270"):
                continue
            if any(math.dist(xy(e), t) < .35 for e in elements.values()):
                continue
            nodes = tuple(sorted(c | d))
            anchors = [(k, pad, n, seg) for (k, pad, *_), (n, seg) in zip(links, (a[0], b[0]))]
            matches[kind, s, t, nodes, elem.get("package")].append((part, sym, elem, sr, tr, anchors))
    rows, accepted = [], {}
    for (kind, s, t, nets, package), options in sorted(matches.items()):
        ref, basis = reference(kind, parts.keys() | elements.keys() | inst.keys())
        labels = {}
        for part, *_ in options:
            ds = part.get("deviceset")
            value = library(dict(kind=kind, device=ds))
            if value and quantity(value):
                labels[ds] = value
        unused = {ds for part, *_ in options if (ds := part.get("deviceset")) in labels
                  and (part.get("library"), ds) not in used}
        trial = compare(kind, nets, info, labels.values())
        row = dict(kind=kind, sch=s, brd=t, nets=nets, package=package, ref=ref,
                   basis=basis, unused=sorted(unused), test=trial, proposal=False)
        rows.append(row)
        # Never choose the best-looking simulated value without independent library support.
        if len(unused) != 1 or not ref or len(matches) != 1:
            continue
        ds = next(iter(unused))
        value = labels[ds]
        if not any(y["passed"] and math.isclose(y["value"], number(value)) for y in trial["trials"]):
            continue
        opts = [o for o in options if o[0].get("deviceset") == ds]
        if len({(o[0].get("device"), o[0].get("library")) for o in opts}) != 1:
            continue
        # For symmetric passives prefer the existing document's rotation convention.
        votes = Counter((i.get("rot","R0"), elements[r].get("rot","R0")) for r,i in inst.items()
                        if r in elements and r.startswith(kind) and elements[r].get("package") == package)
        part, sym, elem, sr, tr, links = max(opts, key=lambda o:votes[o[3],o[4]])
        part.set("name", ref)
        part.set("value", value)
        sym.set("part", ref)
        elem.set("name", ref)
        elem.set("value", value)
        place(sym, s, sr)
        place(elem, t, tr)
        row.update(proposal=True, value=value)
        # The next number is a useful preview but cannot distinguish a deleted
        # last part from a pre-existing numbering gap. Only attempt interior gaps.
        if basis == "gap":
            accepted[ref] = part, sym, elem, links
    if not rows and len(partial) == 1:
        (kind, s, nets), ds = next(iter(partial.items()))
        values = [library(dict(kind=kind, device=x)) for x in ds]
        trial = compare(kind, nets, info, [x for x in values if x and quantity(x)])
        rows.append(dict(kind=kind, sch=s, nets=nets, brd=None, package=None, ref=None,
                         basis="schematic only", test=trial, proposal=False))
    return rows, accepted
