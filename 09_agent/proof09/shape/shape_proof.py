"""Solve exposed EAGLE land and symbol constraints on the damaged pair only.

Preserve the previous engine's successful path. The second search requires
two independent routing witnesses. It never uses a clean design or a scorer.
"""
from collections import defaultdict
from fractions import Fraction
from math import dist, hypot, isfinite
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from iterate09.rebuild import joint
from iterate09.rebuild.joint import pose_evidence, restore, validate
from iterate_extra09 import footprint

geo, base, prior = joint.geo, joint.base, joint.prior
__all__ = ["propose", "verified", "undo", "pose_evidence", "restore", "validate"]


def _half(pad, tr):
    """Projection of a rectangular land, including a pad-local quarter turn."""
    _, turn = joint._rotation({"rot": tr})
    mirror, tilt = joint._rotation(pad)
    dx, dy = float(pad.get("dx"))/2, float(pad.get("dy"))/2
    if mirror or not all(isfinite(v) and v > 0 for v in (dx, dy)):
        raise ValueError("invalid rectangular pad")
    return (dy, dx) if (turn+tilt) % 180 else (dx, dy)


def _blocks(doc, packages):
    """Keep drilled obstacles circular, treat axis-aligned SMDs as actual rectangles."""
    boxes = defaultdict(list)
    discs = defaultdict(list)
    for e in doc["brd"].findall(".//elements/element"):
        options = packages[e.get("library"), e.get("package")]
        if not options:
            raise ValueError("unknown package")
        rot = e.get("rot", "R0")
        for pkg in options:
            for pad in pkg.findall("smd")+pkg.findall("pad"):
                p = geo.pose(geo.xy(pad), e, geo.xy(e))
                if pad.tag == "pad":
                    radius = max(float(pad.get("diameter", 0))/2, float(pad.get("drill", 0))/2+.15)
                    for side in ("1", "16"):
                        discs[side].append((p, radius))
                    continue
                side = pad.attrib["layer"]
                if "M" in rot:
                    side = {"1": "16", "16": "1"}[side]
                try:
                    boxes[side].append((p, _half(pad, rot)))
                except ValueError:
                    radius = hypot(float(pad.get("dx")), float(pad.get("dy")))/2
                    if not isfinite(radius) or radius <= 0:
                        raise ValueError("invalid obstacle")
                    discs[side].append((p, radius))
    for node in doc["brd"].findall(".//signal/via")+doc["brd"].findall(".//plain/hole"):
        radius = max(float(node.get("diameter", 0))/2, float(node.get("drill", 0))/2+.15)
        for side in ("1", "16"):
            discs[side].append((geo.xy(node), radius))
    return boxes, discs


def _separate(p, half, q, other):
    return any(abs(x-y) > u+v+1e-9 for x, y, u, v in zip(p, q, half, other))


def _clear(doc, model, nets, tr, pts, blocks):
    side = "16" if tr.startswith("M") else "1"
    boxes, discs = blocks
    pads = [model["pads"][link[1]] for link in model["mapping"]]
    halves = [_half(pad, tr) for pad in pads]
    if not _separate(pts[0], halves[0], pts[1], halves[1]):
        return False
    for p, pad, half, net in zip(pts, pads, halves, nets):
        if not all(_separate(p, half, q, other) for q, other in boxes[side]):
            return False
        if not joint._rectangular(doc, side, tr, p, net, pad, discs[side]):
            return False
    return True


def _poses(model, nets, position, layers, holes, free):
    """Intersect rigid translations from each terminal's same-net endpoints.

    Quantization follows the legacy EAGLE 0.0001 mm grid. A registered
    centroid restricts the set, but cannot replace a copper witness.
    """
    links = model["mapping"]
    for side, table in ([("1", holes)] if model["drilled"] else layers.items()):
        for turn in (0, 90, 180, 270):
            tr = joint._rotation_text(side == "16", turn)
            if position and tr != position[1]:
                continue
            origins = None
            for link, net in zip(links, nets):
                delta = geo.pose(link[3], {"rot": tr}, (0, 0))
                allowed = {tuple(round(x-d, 4) for x, d in zip(p, delta))
                           for p, hit in table.items() if hit[0] == net}
                origins = allowed if origins is None else origins & allowed
            for t in sorted(origins):
                if position and any(abs(x-y) > .010000001 for x, y in zip(position[0], t)):
                    continue
                pts = tuple(geo.pose(k[3], {"rot": tr}, t) for k in links)
                if pts[0] == pts[1] or any(p not in table or table[p][0] != net
                                           for p, net in zip(pts, nets)):
                    continue
                leaves = sum(table[p][1] == 1 for p in pts)
                if not leaves and not position:
                    continue
                if model["drilled"] and not all(free(net, p, model["pads"][link[1]])
                                               for link, p, net in zip(links, pts, nets)):
                    continue
                yield t, tr, pts, leaves


def _packages(offer, kind, packages):
    """Translate only dimensioned assembly descriptions. Never invent a library."""
    requested = offer["package"]
    yield offer, "native"
    if base._case(kind, requested) == "0603":
        for k, _, _, pkg in sorted(footprint._LANDS):
            if kind == k and not base._compatible(kind, requested, pkg):
                yield dict(offer, package=pkg.upper()), "measured"
    # Rounded lead gauges can describe several different bodies. Restrict
    # to review copies unless the BOM specifies an exact footprint identity.
    gauge = re.fullmatch(r"(?:THROUGH\s*HOLE|THT)\s*,\s*P\s*=\s*(\d+(?:\.\d+)?)\s*MM", requested)
    if not gauge or offer["position"] or offer["catalog"]:
        return
    target = float(gauge[1])
    for name in sorted({name for (lib, name), options in packages.items()
                        for pkg in options if len(ends := pkg.findall("pad")) == 2
                        and abs(dist(*map(geo.xy, ends))-target) <= .08+1e-9}):
        yield dict(offer, package=name.upper()), "gauge"


def _invariant(m):
    """Only symmetric unmarked footprints admit unobserved half-turns."""
    a, b = (m["pads"][k[1]] for k in m["mapping"])
    if any(abs(x+y) > 1e-8 for x, y in zip(geo.xy(a), geo.xy(b))):
        return False
    def signature(pad):
        mirror, turn = joint._rotation(pad)
        return (mirror, turn % 180,
                {k: v for k, v in pad.attrib.items() if k not in ("name", "x", "y", "rot")})
    return signature(a) == signature(b)


def _polar(doc, packages, offer, row):
    """A polar capacitor needs a signed map. Only registered poses can become previews.

    Even a unique site remains a review copy. Connection geometry cannot
    certify potential difference, polarity under load, ESR or rated voltage.
    """
    label = (row.get("device") or "").strip().upper()
    if not label or not row.get("mpn"):
        return
    libraries = doc["sch"].findall(".//schematic/libraries/library")
    boards = doc["brd"].findall(".//board/libraries/library")
    for lib in libraries:
        name = lib.get("name")
        peer = [p for p in boards if p.get("name") == name]
        if (not name or len(peer) != 1 or sum(p.get("name") == name for p in libraries) != 1
                or peer[0].get("urn") != lib.get("urn")):
            continue
        for ds in lib.findall("devicesets/deviceset"):
            deviceset = ds.get("name", "")
            if (ds.get("prefix") != "C" or not re.search("TANT|POL|ELCO|ELECTRO", deviceset, re.I)
                    or re.search("DIODE|BATT|FUSE|TRIM|THERM", deviceset, re.I)
                    or sum(s.get("name") == deviceset for s in lib.findall("devicesets/deviceset")) != 1):
                continue
            gate, = ds.findall("gates/gate")
            symbol, = [s for s in lib.findall("symbols/symbol") if s.get("name") == gate.attrib["symbol"]]
            pins = {p.attrib["name"]: p for p in symbol.findall("pin")}
            if (len(symbol.findall("pin")) != 2 or set(pins) != {"+", "-"}
                    or any(p.get("direction") != "pas" for p in pins.values())):
                continue
            for device in ds.findall("devices/device"):
                code = device.get("name", "")
                model = name, deviceset, code
                pkg = device.get("package", "")
                if ((deviceset+code).upper() != label or pkg.upper() != offer["package"]
                        or sum(d.get("name", "") == code for d in ds.findall("devices/device")) != 1
                        or not base._tech("C", offer, model, device)):
                    continue
                if len(packages.get((name, pkg), [])) != 1:
                    continue
                shape, = packages[name, pkg]
                pads = {p.attrib["name"]: p for p in shape.findall("smd")}
                if (len(shape.findall("smd")) != 2 or set(pads) != {"+", "-"}
                        or any(p.get("layer") != "1" for p in pads.values())
                        or any(p.tag in {"via", "polygon", "pad", "hole"} or (
                            p.tag != "smd" and p.get("layer") in {"1", "16"}) for p in shape)):
                    continue
                connects = device.findall("connects/connect")
                if (len(connects) != 2 or {(p.get("gate"), p.get("pin"), p.get("pad"))
                                         for p in connects} != {(gate.attrib["name"], k, k) for k in pins}):
                    continue
                attrs = {"library": name}
                if lib.get("urn"):
                    attrs["library_urn"] = lib.get("urn")
                attached = device.findall("package3dinstances/package3dinstance")
                if attached:
                    item, = attached
                    attrs["package3d_urn"] = item.attrib["package3d_urn"]
                part = joint.ET.Element("part", deviceset=deviceset, device=code, **attrs)
                elem = joint.ET.Element("element", package=pkg, **attrs)
                links = [(k, k, geo.xy(pins[k]), geo.xy(pads[k])) for k in ("+", "-")]
                candidate = dict(kind="C", pkg=pkg, model=model, mapping=links, pads=pads,
                                 drilled=False, part=part, inst=joint.ET.Element("instance",
                                 gate=gate.attrib["name"]), element=elem, basis="polar")
                if joint._technology(doc, candidate, row):
                    yield candidate


def _models(doc, packages, kind, offer, row):
    if kind == "C":
        yield from _polar(doc, packages, offer, row)
    seen = set()
    for adapted, basis in _packages(offer, kind, packages):
        for m in prior._models(doc, packages, kind, adapted, row):
            key = m["model"], m["part"].get("library_urn"), m["pkg"]
            if key in seen or not joint._technology(doc, m, row):
                continue
            if basis == "measured" and (kind, *m["model"][1:], m["pkg"]) not in footprint._LANDS:
                continue
            if basis == "gauge" and not m["drilled"]:
                continue
            if not offer["position"] and not _invariant(m):
                continue
            seen.add(key)
            yield dict(m, basis=basis)


def _drawing(page):
    """Retain detached label+junction pairs only if otherwise completely vacant."""
    drawing = geo.old._drawing(page)
    empty = defaultdict(list)
    for net in page["sch"].findall(".//nets/net"):
        for seg in net.findall("segment"):
            if sorted(n.tag for n in seg) != ["junction", "label"]:
                continue
            pt = geo.xy(seg.find("junction"))
            if geo.xy(seg.find("label")) == pt:
                empty[pt].append((net.get("name"), seg, "orphan", pt))
    occupied = set(geo.remnant.anchors.pin_positions(
        geo.remnant.anchors.electrical_data(page)).values())
    for pt, options in empty.items():
        if pt in drawing or pt in occupied or len(options) != 1:
            drawing.pop(pt, None)
        else:
            drawing[pt], = options
    return drawing


def _allowed(a, b, center, leaves):
    if "orphan" in (a[2], b[2]):
        return leaves == 2 and "junction" in (a[2], b[2])
    if a[2] == b[2] == "stub":
        # Labels alone are not evidence of a component. Require two
        # outward wires plus two free copper tails at the exact pad pitch.
        return leaves == 2 and prior._outward(a, center) and prior._outward(b, center)
    return bool({a[2], b[2]} & {"wire", "junction", "direct"})


def _candidates(doc, ref, row, offer, detail):
    packages, layers = geo.remnant._routes(doc)
    models = list(_models(doc, packages, ref[0], offer, row))
    detail["shapeModels"] = len(models)
    if not models:
        return
    holes, free, transitions = joint._holes(doc, layers)
    blocks = _blocks(doc, packages)
    elements = [geo.xy(e) for e in doc["brd"].findall(".//elements/element")]
    disputed = geo.dl.disputed(doc)
    gaps = joint._contact_gaps(doc)
    detail["openNetworks"] = len(gaps)
    cache = {}
    routes = {}
    for side, table in list(layers.items())+[("drill", holes)]:
        routes[side] = defaultdict(dict)
        for pt, hit in table.items():
            routes[side][hit[0]][pt] = hit
    for index, page in enumerate(geo.old.loose._sheets(doc), 1):
        sheet = page["sch"].find(prior._SHEETS)
        addresses = prior._addresses(sheet)
        symbols = [geo.xy(i) for i in sheet.findall("instances/instance")]
        drawing = _drawing(page)
        for m in models:
            links = m["mapping"]
            for center, rot, a, b in geo.alternatives(drawing, [k[2] for k in links]):
                nets = a[0], b[0]
                if a[0] == b[0] or any(dist(center, xy) < .15 for xy in symbols):
                    continue
                if gaps.intersection(nets):
                    detail["blockedByOpen"] = True
                    continue
                if disputed.intersection(nets):
                    continue
                key = id(m), nets
                if key not in cache:
                    scope = {side: table[nets[0]] | table[nets[1]]
                             for side, table in routes.items() if table.get(nets[0]) and table.get(nets[1])}
                    leads = scope.pop("drill", {})
                    cache[key] = list(_poses(m, nets, offer["position"], scope, leads, free))
                for t, tr, pts, count in cache[key]:
                    if not _allowed(a, b, center, count) or any(dist(t, xy) < .3 for xy in elements):
                        continue
                    if not m["drilled"] and not _clear(doc, m, nets, tr, pts, blocks):
                        continue
                    bridge = sum(p in transitions for p in pts) if m["drilled"] else 0
                    # A non-centred schematic symbol can have two origins
                    # for the same terminal sites. Track that ambiguity below.
                    site = tuple(sorted((x[3], x[0], q, addresses[x[1]]) for x, q in zip((a, b), pts)))
                    assignment = (index, m["model"], m["pkg"], m["part"].get("library_urn"),
                                  t, tr.startswith("M"), site)
                    add = [(pin, pad, x[0], x[1]) for (pin, pad, *_), x in zip(links, (a, b))]
                    yield assignment, dict(m, ref=ref, nets=nets, links=add, center=center, rot=rot,
                                           t=t, tr=tr, leaves=count-bridge, sheet=index,
                                           segments=[list(addresses[x[1]]) for x in (a, b)],
                                           terminals=[a[2], b[2]], transitions=bridge)


def _solve(data, row, ref, info):
    offer = prior._offer(ref, row)
    if not offer:
        return None, info
    doc = geo.analyze(data)[2]
    networks = prior._topology(doc)
    detail = info["jointEvidence"]
    groups = defaultdict(list)
    for key, slot in _candidates(doc, ref, row, offer, detail):
        groups[key].append(slot)
    detail["shapeBindings"] = len(groups)
    detail["shapeSheets"] = sorted({key[0] for key in groups})
    if not groups:
        return None, info
    # A single remaining board-library footprint can suggest the body
    # of a gauge-only through-hole part. Never use this as release evidence.
    if len(groups) > 1 and all(f[0]["basis"] == "gauge" for f in groups.values()):
        inventory = {(e.get("library"), e.get("package"))
                     for e in doc["brd"].findall(".//elements/element")}
        spare = set(geo.remnant._routes(doc)[0])-inventory
        if len(spare) == 1:
            orphan = {k: v for k, v in groups.items() if (k[1][0], k[2]) in spare}
            if len(orphan) == 1:
                groups = orphan
                detail["orphanBodyHypothesis"] = True
    if len(groups) != 1:
        return None, dict(info, reason="ambiguous binding" if len(detail["shapeSheets"]) == 1
                          else "competing sheets", candidates=len(groups),
                          sheetCandidates=detail["shapeSheets"])
    family, = groups.values()
    origins = {s["center"] for s in family}
    detail["symbolOrigins"] = len(origins)
    unfixed = family[0]["basis"] == "polar" and not offer["position"]
    if len(origins) != 1 or unfixed:
        # A label can constrain both endpoints without preserving the symbol's
        # origin. Do not turn a drawing preference into a physical assignment.
        detail["poseAlternatives"] = [dict(sheet=s["sheet"], schematic=s["center"],
                                          symbolRotation=s["rot"], package=s["pkg"],
                                          board=s["t"], placement=s["tr"]) for s in family]
        detail["polarityUnverified"] = unfixed
        return None, dict(info, reason="ambiguous binding", candidates=len(family),
                          sheetCandidates=detail["shapeSheets"])
    slot = min(family, key=lambda s: (s["rot"] not in ("R0", "R90"), s["rot"], s["tr"]))
    evidence = {k: slot[k] for k in ("segments", "terminals", "transitions")}
    evidence.update(sharedNets=sum(networks[n.upper()] > 1 for n in slot["nets"]),
                    otherSheets=info["sheetCount"]-1, labelledPair=slot["terminals"] == ["stub", "stub"])
    if offer["position"]:
        reg = row["placement"]
        evidence.update(anchors=reg["anchors"], faceConflicts=reg.get("conflicts", 0),
                        calibrated=bool(reg.get("transform")))
    info.update(sheet=slot["sheet"], sheetEvidence=evidence, candidates=1,
                sheetCandidates=[slot["sheet"]])
    value = geo.marked(Fraction(str(offer["q"])), ref[0])
    if ref[0] == "C" and row.get("voltage"):
        rating = row["voltage"]
        if not isinstance(rating, (int, float)) or not isfinite(rating) or rating <= 0:
            return None, dict(info, reason="invalid voltage")
        suffix = "/"+format(rating, "g")+"V"
        if str(row.get("label", "")).endswith(suffix):
            value += suffix
    copy = prior._assemble(doc, dict(slot, value=value))
    _, parts, rebuilt = geo.analyze(copy)
    check = parts.get(ref)
    if (not check or geo.dl.value(check) != offer["q"] or geo.dl.wires(check) != set(slot["nets"])
            or geo.verify_delta(data, copy, ["lost:"+ref]) or not prior._local(data, copy, info)):
        return None, dict(info, reason="inverse or electrical check failed")
    if slot["basis"] == "measured" and not footprint.chip(rebuilt, ref, "0603"):
        return None, dict(info, reason="unverified package alias")
    installed = {(p.get("library"), p.get("deviceset"), p.get("device", ""))
                 for p in doc["sch"].findall(".//parts/part")}
    technology = pose_evidence(copy, ref, row)
    detail.update(shapeProof=True, shapeBasis=slot["basis"], symbolOrigins=len(origins),
                  rectangular=not slot["drilled"], tracedPads=2)
    # Never approve a gauge, an orphan label, or an unknown symbol origin.
    ambiguous = any(sum(lib.get("name") == slot["model"][0] for lib in root.findall(
        ".//libraries/library")) != 1 for root in doc.values())
    strict = (not ambiguous and slot["basis"] in ("native", "measured")
              and "orphan" not in slot["terminals"])
    return copy, dict(info, materialized=True, reason="paired land constraints", strict=strict,
                      technology=technology, metadataPreview=technology["status"] != "none",
                      libraryAmbiguous=ambiguous, package=slot["pkg"], usedPlacement=bool(offer["position"]),
                      unusedModel=slot["model"] not in installed, orientations=len(family),
                      drilled=slot["drilled"], leaves=slot["leaves"])


def propose(data, bom, ref=None):
    """Run the fallback only after the previous engine verified the missing identity."""
    copy, info = joint.propose(data, bom, ref)
    if copy or info["reason"] not in ("no joint geometry", "repair contacts and rescan"):
        return copy, info
    try:
        target = info["ref"]
        return _solve(data, bom[target], target, info)
    except joint._INVALID:
        return None, dict(info, reason="invalid or unsupported input")


def verified(data, copy, bom, ref=None):
    fresh, info = propose(data, bom, ref)
    return bool(info["materialized"] and fresh == copy and prior._local(data, copy, info))


def undo(data, copy, bom, ref=None):
    if not verified(data, copy, bom, ref):
        raise ValueError("unverified shape transaction")
    return dict(data)
