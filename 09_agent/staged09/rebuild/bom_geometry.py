"""One component at a time from a fitted assembly row and surviving EAGLE geometry.

Import as staged09.rebuild.bom_geometry. Never read a clean file, clone a
neighbour, infer a missing designator from numbering, or modify input files.
"""
from fractions import Fraction
from math import dist, hypot, isfinite, radians, tan
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET

AGENT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(AGENT / "independent09"), str(AGENT)]
import new_geometry as geo
from nominal09.catalogue import fitted
from fresh_limits import clue

_BAD = re.compile("POL|TANT|ELECTRO|POT|THERM|TRIM|DIODE|ELCO|BATT|CELEC|FUSE", re.I)
_MISSING = re.compile(r"[RC][1-9][0-9]{0,5}")


def _case(kind, name):
    match = re.fullmatch(r"(?:EIA[-_ ]?|"+kind+r"[-_]?)?(0201|0402|0603|0805|1206|1210|1812|2010|2512)",
                         name.upper())
    if match:
        return match[1]
    if name in {"603", "805", "402"}:
        return "0"+name


def _offer(ref, row):
    if not isinstance(row, dict) or any(row.get(k) for k in ("dnp", "conflict", "conflicts", "ambiguous", "blocked")):
        return
    kind = ref[0]
    if row.get("fitted", True) is not True or row.get("kind", kind) != kind:
        return
    pkg = (row.get("package") or "").strip().upper()
    code = (row.get("mpn") or "").strip().upper()
    if any(v in {"DNP", "DNI", "NC", "TBD", "NF", "DO NOT FIT"} for v in (code, pkg)):
        return
    q = row.get("q")
    basis = "assembly"
    position = None
    placement = row.get("placement")
    if placement is not None:
        position = _registered(placement)
        if not position:
            return
        label = placement["package"].strip().upper()
        if pkg and not _compatible(kind, pkg, label):
            return
        pkg = pkg or label
        expected_q = placement.get("q")
        if expected_q is None or (q is not None and q != expected_q):
            return
        if q is None:
            basis, q = "registered placement", expected_q
    spec = fitted.catalog().get(fitted.prev.normal(code)) if code else None
    if spec:
        _, expected, body, value, _ = spec
        if kind != expected or (pkg and _case(kind, pkg) != body) or q not in (None, value):
            return
        if q is None:
            basis = "manufacturer"
        q, pkg = value, pkg or body
    if (type(q) not in (int, float) or not isfinite(q) or q <= 0 or not pkg
            or re.fullmatch(r"[RC][0-9]{4}", pkg) and pkg[0] != kind):
        return
    return dict(q=q, package=pkg, code=code, catalog=bool(spec), position=position, basis=basis)


def _compatible(kind, target, actual):
    return target == actual.upper() or bool(_case(kind, target) and _case(kind, target) == _case(kind, actual))


def _tech(kind, offer, model, device):
    # A fixed part must not silently become a user-valued device.
    for label in model[1:]:
        if clue(kind, label):
            value = geo.dl.rated(label, kind)
            if not value or value[0] != offer["q"]:
                return False
    tech = device.findall("technologies/technology")
    if len(tech) > 1 or tech and tech[0].get("name"):
        return False
    for attr in device.findall("technologies/technology/attribute"):
        tag, value = attr.get("name", "").upper(), attr.get("value", "").strip()
        if not value:
            continue
        if tag in ("DNP", "DNI", "DNF") and value.upper() not in ("NO", "0", "FALSE"):
            return False
        if tag == "VALUE":
            result = geo.dl.rated(value, kind)
            if not result or result[0] != offer["q"]:
                return False
        if fitted.op._key(tag) in fitted.DIRECT | fitted.GENERIC and value.upper() != offer["code"]:
            return False
    return True


def _models(doc, packages, kind, offer):
    def library(node):
        return node.get("name"), node.get("urn", "")

    target = offer["package"]
    board = {id(pkg): library(lib) for lib in doc["brd"].findall(".//board/libraries/library")
             for pkg in lib.findall("packages/package")}
    libs = doc["sch"].findall(".//schematic/libraries/library")
    for lib in libs:
        if sum(library(peer) == library(lib) for peer in libs) != 1:
            continue
        for ds in lib.findall("devicesets/deviceset"):
            if sum(d.get("name") == ds.get("name") for d in lib.findall("devicesets/deviceset")) != 1:
                continue
            gates = ds.findall("gates/gate")
            if ds.get("prefix") != kind or len(gates) != 1:
                continue
            gate, = gates
            symbols = [s for s in lib.findall("symbols/symbol") if s.get("name") == gate.get("symbol")]
            if len(symbols) != 1 or len(symbols[0].findall("pin")) != 2:
                continue
            pins = {p.get("name"): p for p in symbols[0].findall("pin")}
            if any(p.get("direction", "pas") != "pas" for p in pins.values()):
                continue
            for device in ds.findall("devices/device"):
                pkg = device.get("package", "")
                model = lib.get("name"), ds.get("name"), device.get("name", "")
                if sum(d.get("name", "") == model[2] for d in ds.findall("devices/device")) != 1:
                    continue
                if (not pkg or not _compatible(kind, target, pkg)
                        or _BAD.search(" ".join((*model, pkg, gate.get("symbol"))))
                        or not _tech(kind, offer, model, device)):
                    continue
                boards = packages.get((model[0], pkg), [])
                # Duplicate footprints with distinct URNs still make placement ambiguous.
                if len(boards) != 1 or board[id(boards[0])] != library(lib):
                    continue
                shape, = boards
                drilled = shape.find("pad") is not None
                tag = "pad" if drilled else "smd"
                if (len(shape.findall(tag)) != 2 or any(p.tag in ("via", "hole", "polygon")
                        or (p.tag != tag and (p.tag in ("smd", "pad") or p.get("layer") in ("1", "16")))
                        for p in shape)):
                    continue
                pads = {p.get("name"): p for p in shape.findall(tag)}
                if drilled:
                    if any(not geo.thru._valid_pad(p) for p in pads.values()):
                        continue
                elif any(p.get("layer") != "1" or min(float(p.get("dx", 0)), float(p.get("dy", 0))) <= 0
                         for p in pads.values()):
                    continue
                allowed = ({"1", "2"}, {"A", "B"}, {"P$1", "P$2"})
                links = device.findall("connects/connect")
                if (len(links) != 2 or set(pins) not in allowed or set(pads) not in allowed
                        or set(pins) != {c.get("pin") for c in links}
                        or set(pads) != {c.get("pad") for c in links}
                        or any(c.get("gate") != gate.get("name") for c in links)):
                    continue
                mapping = [(a, b, geo.xy(pins[a]), geo.xy(pads[b])) for c in links
                           for a, b in [(c.get("pin"), c.get("pad"))]]
                part = ET.Element("part", library=model[0], deviceset=model[1], device=model[2])
                elem = ET.Element("element", library=model[0], package=pkg)
                attrs = device.findall("package3dinstances/package3dinstance")
                if len(attrs) > 1 or attrs and not attrs[0].get("package3d_urn"):
                    continue
                for node in (part, elem):
                    if lib.get("urn"):
                        node.set("library_urn", lib.get("urn"))
                    if attrs:
                        node.set("package3d_urn", attrs[0].get("package3d_urn"))
                yield dict(kind=kind, pkg=pkg, model=model, mapping=mapping, pads=pads, drilled=drilled,
                           part=part, inst=ET.Element("instance", gate=gate.get("name")), element=elem)


def _registered(position):
    if (not isinstance(position, dict) or position.get("strong") is not True
            or position.get("side") not in {"front", "back"} or position.get("unit") != "mm"
            or not position.get("package") or position.get("conflicts")
            or position.get("anchors", 0) < 3):
        return
    x, y, angle = (position[k] for k in ("x", "y", "rotation"))
    if not all(type(v) in (int, float) and isfinite(v) for v in (x, y, angle)):
        return
    angle %= 360
    turn = round(angle / 90) * 90
    if abs(angle - turn) > .100000001:
        return
    return (x, y), ("MR" if position["side"] == "back" else "R")+str(turn % 360)


def _blocks(doc, packages, side):
    # Use the union for installed ambiguous package names. No unrelated library
    # may mask a blocked candidate just by sharing another library's name.
    for e in doc["brd"].findall(".//elements/element"):
        options = packages[e.get("library"), e.get("package")]
        if not options:
            raise ValueError("unknown obstacle")
        for pkg in options:
            for pad in pkg.findall("smd")+pkg.findall("pad"):
                layer = pad.get("layer")
                if "M" in e.get("rot", ""):
                    layer = {"1": "16", "16": "1"}.get(layer)
                if pad.tag == "smd" and layer != side:
                    continue
                yield geo.pose(geo.xy(pad), e, geo.xy(e)), max(
                    hypot(float(pad.get("dx", 0)), float(pad.get("dy", 0)))/2,
                    float(pad.get("diameter", 0))/2, float(pad.get("drill", 0))/2+.15)
    for node in doc["brd"].findall(".//signal/via")+doc["brd"].findall(".//plain/hole"):
        yield geo.xy(node), max(float(node.get("diameter", 0))/2, float(node.get("drill", 0))/2+.15)


def _placed(doc, m, nets, position, routes, blocks):
    # An external centroid constrains the search. It cannot supply either net.
    center, tr = position
    side = "16" if tr.startswith("M") else "1"
    offsets = [geo.pose(link[3], {"rot": tr}, (0, 0)) for link in m["mapping"]]
    centers = set()
    for offset, net in zip(offsets, nets):
        for p, hit in routes.items():
            if hit[0] != net:
                continue
            origin = tuple(round(x-d, 4) for x, d in zip(p, offset))
            if all(abs(x-y) <= .010000001 for x, y in zip(origin, center)):
                centers.add(origin)
    for t in centers:
        pts = tuple(geo.pose(k[3], {"rot": tr}, t) for k in m["mapping"])
        leaves = planes = 0
        for net, p, link in zip(nets, pts, m["mapping"]):
            pad = m["pads"][link[1]]
            hit = routes.get(p)
            if hit is not None:
                if hit[0] != net:
                    break
                if m["drilled"] and not blocks(net, p, pad):
                    break
                leaves += int(hit[1] == 1)
            elif (not m["drilled"] and geo.old.vacancy.ground(net)
                  and geo.old._clear(doc, side, p, .12+hypot(float(pad.get("dx")), float(pad.get("dy")))/2,
                                     net, blocks)):
                planes += 1
            else:
                break
        else:
            if planes < 2:
                yield t, tr, pts, leaves, bool(planes)


def _contact_clear(doc, side, p, net, pad, obstacles):
    """Conservatively bound the pad and any foreign copper swept by line or arc."""
    radius = hypot(float(pad.get("dx")), float(pad.get("dy")))/2
    if any(dist(p, q) <= radius+r for q, r in obstacles):
        return False
    for signal in doc["brd"].findall(".//signals/signal"):
        if signal.get("name") == net:
            continue
        for wire in signal.findall("wire"):
            if wire.get("layer") != side:
                continue
            a, b = geo.remnant._vertices(wire)
            arc = abs(float(wire.get("curve", 0)))
            if not isfinite(arc) or arc > 180 or (arc and a == b):
                return False
            reach = radius + float(wire.get("width", 0))/2 + dist(a, b)/2*tan(radians(arc)/4)
            if geo.old.vacancy._edge(p, a, b) <= reach:
                return False
    return True


def _physical(doc, m, nets, position, packages, layers, holes, free, obstacles):
    if position:
        side = "16" if position[1].startswith("M") else "1"
        routes, blocks = (holes, free) if m["drilled"] else (layers.get(side, {}), obstacles[side])
        options = _placed(doc, m, nets, position, routes, blocks)
    elif m["drilled"]:
        yield from geo.physical(doc, m, nets, packages, layers, holes, free)
        return
    else:
        pkg = packages[m["model"][0], m["pkg"]][0]
        options = geo.old._witnesses(doc, layers, m["mapping"], nets, pkg, geo.old._tails(doc, layers),
                                     list(geo.old.vacancy._obstacles(doc, packages)), True)
    for t, tr, pts, count, plane in options:
        side = "16" if tr.startswith("M") else "1"
        if not m["drilled"] and not all(_contact_clear(doc, side, pt, net, m["pads"][link[1]], obstacles[side])
                                        for pt, net, link in zip(pts, nets, m["mapping"])):
            continue
        if all(geo.pose(k[3], {"rot": tr}, t) == p for k, p in zip(m["mapping"], pts)):
            yield t, tr, pts, count, plane


def _choices(doc, ref, offer):
    packages, layers = geo.remnant._routes(doc)
    _, holes, free = geo.thru._copper(doc)
    drawing = geo.old._drawing(doc)
    obstacles = {side: list(_blocks(doc, packages, side)) for side in ("1", "16")}
    disputed = geo.dl.disputed(doc)
    symbols = [geo.xy(i) for i in doc["sch"].findall(".//instances/instance")]
    elements = [geo.xy(i) for i in doc["brd"].findall(".//elements/element")]
    for m in _models(doc, packages, ref[0], offer):
        links = m["mapping"]
        for center, rot, a, b in geo.alternatives(drawing, [x[2] for x in links]):
            nets = a[0], b[0]
            if (a[0] == b[0] or not {a[2], b[2]}.intersection(("wire", "junction", "direct"))
                    or any(dist(x, center) < .15 for x in symbols)):
                continue
            contested = bool(disputed.intersection(nets))
            if contested and (a[2], b[2]) != ("wire", "wire"):
                continue
            actual = [(k, pad, x[0], x[1]) for (k, pad, *_), x in zip(links, (a, b))]
            for t, tr, pts, count, plane in _physical(doc, m, nets, offer["position"], packages, layers,
                                                       holes, free, obstacles):
                if (plane and contested) or any(dist(x, t) < .3 for x in elements):
                    continue
                # Only a simultaneous swap at the same two nonpolar terminals is equivalent.
                key = (m["model"], m["pkg"], m["part"].get("library_urn"), t, tr.startswith("M"),
                       center, tuple(sorted((x[3], x[0], q) for x, q in zip((a, b), pts))))
                yield key, dict(m, ref=ref, nets=nets, links=actual, center=center, rot=rot, t=t, tr=tr,
                                plane=plane, contested=contested, leaves=count)


def _inverse(data, copy, ref):
    if set(copy) != set(data) or set(data) != {"sch", "brd"}:
        return False
    roots = {k: ET.fromstring(v) for k, v in copy.items()}
    for key, parent, tag, attr, expected in (
        ("sch", "parts", "part", "name", 1), ("sch", "instances", "instance", "part", 1),
        ("sch", "segment", "pinref", "part", 2), ("brd", "elements", "element", "name", 1),
        ("brd", "signal", "contactref", "element", 2)
    ):
        changes = [(p, n) for p in roots[key].iter(parent) for n in p.findall(tag) if n.get(attr) == ref]
        if len(changes) != expected:
            return False
        for p, n in changes:
            p.remove(n)
    return all(ET.tostring(roots[k]) == ET.tostring(ET.fromstring(data[k])) for k in roots)


def _propose(data, bom, requested, info):
    _, _, doc = geo.analyze(data)
    present = {n.get(attr, "").upper() for root in doc.values() for n in root.iter()
               for attr in (("name",) if n.tag in ("part", "element") else ("part", "element"))}
    missing = [r for r, row in bom.items() if _MISSING.fullmatch(r)
               and r not in present and not row.get("dnp")]
    if not missing:
        return None, dict(info, reason="no missing fitted reference")
    if len(missing) != 1 or requested not in (None, missing[0]):
        return None, dict(info, reason="unresolved reference assignment")
    ref, = missing
    info["ref"] = ref
    offer = _offer(ref, bom[ref])
    if not offer:
        return None, dict(info, reason="unsupported or conflicting assembly row")
    info.update(q=offer["q"], catalog=offer["catalog"], valueBasis=offer["basis"])
    if len(doc["sch"].findall(".//sheets/sheet")) != 1:
        return None, dict(info, reason="unsupported sheet count")
    choices = {}
    for key, slot in _choices(doc, ref, offer):
        choices.setdefault(key, []).append(slot)
    info.update(candidates=len(choices))
    if len(choices) != 1:
        return None, dict(info, reason="ambiguous binding" if choices else "no joint geometry")
    family, = choices.values()
    slot = min(family, key=lambda x: (x["rot"] not in ("R0", "R90"), x["rot"], x["tr"]))
    value = geo.marked(Fraction(str(offer["q"])), ref[0])
    result = geo.gate.assemble(doc, {}, dict(slot, value=value))
    check = geo.analyze(result)[1].get(ref)
    if (not check or geo.dl.value(check) != offer["q"] or geo.dl.wires(check) != set(slot["nets"])
            or geo.verify_delta(data, result, ["lost:"+ref]) or not _inverse(data, result, ref)):
        return None, dict(info, reason="inverse or electrical check failed")
    installed = {(p.get("library"), p.get("deviceset"), p.get("device", ""))
                 for p in doc["sch"].findall(".//parts/part")}
    # The legacy independent reader cannot identify an unversioned library
    # by name if a managed library shares the same name. Keep such copies for review.
    ambiguous = not slot["part"].get("library_urn") and any(
        sum(lib.get("name") == slot["model"][0] for lib in root.findall(".//libraries/library")) != 1
        for root in doc.values())
    strict = not (slot["plane"] or slot["contested"] or ambiguous)
    return result, dict(info, reason="assembly and joint geometry", materialized=True,
                        strict=strict, usedPlacement=bool(offer["position"]), libraryAmbiguous=ambiguous,
                        unusedModel=slot["model"] not in installed,
                        package=slot["pkg"], orientations=len(family),
                        **{k: slot[k] for k in ("plane", "drilled", "contested", "leaves")})


def propose(data, bom, ref=None):
    """Return a review copy. strict describes local evidence only, not board acceptance."""
    info = dict(materialized=False, candidates=0, ref=None, reason="", q=None, plane=False,
                drilled=False, contested=False, strict=False, unusedModel=False, catalog=False,
                usedPlacement=False, valueBasis="", libraryAmbiguous=False)
    if not isinstance(data, dict) or set(data) != {"sch", "brd"} or not isinstance(bom, dict):
        return None, dict(info, reason="invalid input pair")
    if not bom:
        return None, dict(info, reason="no assembly evidence")
    try:
        return _propose(data, bom, ref, info)
    except (ValueError, TypeError, IndexError, KeyError, AttributeError, ArithmeticError, ET.ParseError,
            StopIteration):
        return None, dict(info, reason="invalid or unsupported input")


def verified(data, copy, bom, ref=None):
    fresh, info = propose(data, bom, ref)
    return bool(info["materialized"] and fresh == copy and _inverse(data, copy, info["ref"]))


def undo(data, copy, bom, ref=None):
    """Remove exactly seven additions, compare the XML, then preserve original bytes."""
    if not verified(data, copy, bom, ref):
        raise ValueError("unverified assembly transaction")
    return dict(data)
