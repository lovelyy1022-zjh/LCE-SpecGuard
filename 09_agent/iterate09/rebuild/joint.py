"""Rebuild a two-terminal branch from the current EAGLE pair and registered evidence.

Only local candidates are returned. Hidden technology properties are always
preview-only, even when the footprint contains an explicit text anchor.
"""
from fractions import Fraction
from collections import Counter
from math import dist, hypot, isfinite, radians, tan
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET

_AGENT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(_AGENT/"advance09"), str(_AGENT)]
from advance09.geometry import recover as prior
from advance09 import simulation

geo, base = prior.geo, prior.base
_INVALID = (ValueError, TypeError, LookupError, AttributeError, ArithmeticError, ET.ParseError, StopIteration)


def _rotation(node):
    match = re.fullmatch(r"(M?)R(-?\d+(?:\.\d+)?)", node.get("rot", "R0"))
    if not match or not isfinite(float(match[2])) or float(match[2]) % 90:
        raise ValueError("unsupported orientation")
    return bool(match[1]), int(float(match[2])) % 360


def _rotation_text(back, angle):
    return ("MR" if back else "R")+str(angle % 360)


def _profile(doc, element, fields):
    """Project only named technology text. NAME/VALUE captions are unrelated."""
    back, angle = _rotation(element)
    loc = geo.xy(element)
    if not all(isfinite(x) for x in loc):
        raise ValueError("invalid centre")
    packages = [pkg for lib in doc["brd"].findall(".//board/libraries/library")
                if lib.get("name") == element.get("library") and
                lib.get("urn", "") == element.get("library_urn", "")
                for pkg in lib.findall("packages/package") if pkg.get("name") == element.get("package")]
    if len(packages) > 1:
        raise ValueError("ambiguous text library")
    texts = packages[0].findall("text") if packages else []
    result, anchored = {}, []
    layer = "28" if back else "27"
    for name in sorted(fields):
        refs = [n for n in texts if (n.text or "").strip().upper() == ">"+name]
        x, y = element.attrib["x"], element.attrib["y"]
        size, turn = "1.778", angle
        if refs:
            text, = refs
            mirror, tilt = _rotation(text)
            size = text.get("size", size)
            offset = geo.xy(text)
            if (mirror or text.get("layer") != "27" or not 0 < float(size) <= 100
                    or not all(isfinite(v) for v in offset)):
                raise ValueError("unusable technology anchor")
            x, y = (format(n, ".12g") for n in geo.pose(offset, element, loc))
            turn = (angle+tilt) % 360
            anchored.append(name)
        attrs = dict(x=x, y=y, layer=layer, size=size, display="off")
        if back or turn:
            attrs["rot"] = _rotation_text(back, turn)
        result[name] = attrs
    return result, dict(layer=layer, rotation=_rotation_text(back, angle), anchors=anchored,
                        fields=sorted(fields), certified=False)


def _semantic(pair, ref, item):
    # Reuse the independent BOM/library intersection, whitelist and lexical guard.
    clean, status = simulation.restore(pair, ref, item)
    if status != "semantic":
        return pair, dict(status=status, layer=None, rotation=None, anchors=[], fields=[], certified=False)
    doc = simulation.anchors.parse_pair(clean)
    fields, element = simulation.declarations(doc, ref)
    poses, detail = _profile(doc, element, fields)
    for node in element.findall("attribute"):
        if node.get("name") in poses:
            node.attrib.update(poses[node.get("name")])
    return geo.gate.serial(doc), dict(detail, status="semantic")


def pose_evidence(pair, ref, item):
    """Report the source of each hidden text location before adding metadata."""
    try:
        return _semantic(pair, ref, item)[1]
    except _INVALID:
        return dict(status="unconfirmed", layer=None, rotation=None, anchors=[], fields=[], certified=False)


def validate(initial, saved, ref, item):
    """Validate all supported fields, then detach them and compare both full trees."""
    try:
        if set(saved) != {"sch", "brd"} or initial["sch"] != saved["sch"]:
            return False
        expected, detail = _semantic(initial, ref, item)
        if detail["status"] != "semantic" or expected != saved:
            return False
        doc = simulation.anchors.parse_pair(saved)
        fields, element = simulation.declarations(doc, ref)
        for name, value in fields.items():
            node, = [n for n in element.findall("attribute") if n.get("name") == name]
            if (list(node) or node.text or node.tail or node.get("display") != "off"
                    or value != node.get("value") or value != item["attrs"][name]):
                return False
            element.remove(node)
        before = simulation.anchors.parse_pair(initial)
        return all(ET.tostring(doc[k]) == ET.tostring(before[k]) for k in before)
    except _INVALID:
        return False


def restore(pair, ref, item):
    """Return a separate metadata preview. Never execute model text or SPICE code."""
    try:
        result, detail = _semantic(pair, ref, item)
        if detail["status"] == "semantic" and not validate(pair, result, ref, item):
            return pair, "unconfirmed"
        return result, detail["status"]
    except _INVALID:
        return pair, "unconfirmed"


def _overlap(a, b, center, half, radius):
    """Clip a centreline against the rectangle expanded by its stroke radius.

    Rounded corners are bounded by square corners. An arc is inflated separately.
    """
    lo, hi = 0.0, 1.0
    for x, y, c, h in zip(a, b, center, half):
        lower, upper = c-h-radius, c+h+radius
        d = y-x
        if d == 0:
            if not lower <= x <= upper:
                return False
        else:
            first, last = (lower-x)/d, (upper-x)/d
            lo, hi = max(lo, min(first, last)), min(hi, max(first, last))
            if lo > hi:
                return False
    return True


def _rectangular(doc, face, tr, pt, net, pad, obstacles):
    """Check actual cardinal SMD extents. No centre-to-circle rejection of nearby tracks."""
    _, turn = _rotation({"rot": tr})
    mirror, tilt = _rotation(pad)
    dx, dy = float(pad.get("dx"))/2, float(pad.get("dy"))/2
    if mirror or not all(isfinite(v) and v > 0 for v in (dx, dy)):
        return False
    half = (dy, dx) if (turn+tilt) % 180 else (dx, dy)
    for q, r in obstacles:
        gap = hypot(*(max(0, abs(x-y)-h) for x, y, h in zip(pt, q, half)))
        if gap <= r:
            return False
    for signal in doc["brd"].findall(".//signals/signal"):
        if signal.get("name") == net:
            continue
        for wire in signal.findall("wire"):
            if wire.get("layer") != face:
                continue
            a, b = geo.remnant._vertices(wire)
            width, arc = float(wire.get("width", 0)), abs(float(wire.get("curve", 0)))
            if (not all(isfinite(v) for v in (*a, *b, width, arc))
                    or width < 0 or arc > 180 or (arc and a == b)):
                return False
            reach = width/2 + dist(a, b)/2*tan(radians(arc)/4)
            if _overlap(a, b, pt, half, reach):
                return False
    return True


def _holes(doc, layers):
    """Merge same-net inner-layer ends with outer witnesses at a vacant plated lead."""
    holes, free, transitions = prior._through(doc, layers)
    inner = {}
    for signal in doc["brd"].findall(".//signals/signal"):
        for wire in signal.findall("wire"):
            layer = wire.get("layer")
            if layer not in {str(i) for i in range(2, 16)}:
                continue
            for pt in geo.remnant._vertices(wire):
                inner.setdefault(pt, Counter())[signal.get("name"), layer] += 1
    for pt, tips in inner.items():
        if pt not in holes:
            continue  # Need a surviving outer-layer contact too.
        net, degree, _, faces = holes[pt]
        if any(n != net for n, _ in tips):
            holes.pop(pt)
            transitions.discard(pt)
            continue
        if degree == 1 or min(tips.values()) == 1:
            transitions.add(pt)
            degree = 1
        holes[pt] = net, degree, pt, tuple(sorted(set(faces) | {side for _, side in tips}))
    return holes, free, transitions


def _landings(doc, model, nets, position, packages, layers, holes, free, obstacles):
    if model["drilled"] or not position:
        yield from base._physical(doc, model, nets, position, packages, layers, holes, free, obstacles)
        return
    side = "16" if position[1].startswith("M") else "1"
    blocks = obstacles[side]
    for t, tr, points, leaves, plane in base._placed(doc, model, nets, position, layers.get(side, {}), blocks):
        links = model["mapping"]
        if len(set(points)) != 2:
            continue
        if all(geo.pose(link[3], {"rot": tr}, t) == p and
               _rectangular(doc, side, tr, p, net, model["pads"][link[1]], blocks)
               for p, net, link in zip(points, nets, links)):
            yield t, tr, points, leaves, plane


def _holes_to_plane(doc, model, nets, holes, free, obstacles):
    """One traced plated lead and a solid ground-return outline. Review only."""
    ground = [i for i, name in enumerate(nets) if geo.old.vacancy.ground(name)]
    if len(ground) != 1:
        return
    ret, = ground
    live = 1-ret
    links = model["mapping"]
    pad = model["pads"][links[ret][1]]
    radius = float(pad.get("diameter", 0))/2 or float(pad.get("drill"))/2+.2
    for loc, (net, count, _, faces) in holes.items():
        if net != nets[live] or count != 1 or not free(net, loc, model["pads"][links[live][1]]):
            continue
        for angle in (0, 90, 180, 270):
            tr = "R"+str(angle)
            delta = geo.pose(links[live][3], {"rot": tr}, (0, 0))
            t = tuple(round(x-y, 4) for x, y in zip(loc, delta))
            pts = tuple(geo.pose(k[3], {"rot": tr}, t) for k in links)
            q = pts[ret]
            if q in holes or pts[live] != loc or not free(nets[ret], q, pad):
                continue
            if all(geo.old._clear(doc, face, q, radius+.12, nets[ret], obstacles[face])
                   for face in ("1", "16")):
                yield t, tr, pts, 1, True


def _contact_gaps(doc):
    """Use the current pair only. Never carry pre-repair alarms across stages."""
    anchors = geo.remnant.anchors
    _, elems, _, wanted, actual, _ = anchors.connectivity(anchors.electrical_data(doc))
    return {net for key, net in wanted.items() if key[0] in elems and not actual.get(key)}


def _technology(doc, model, row):
    """A direct contradiction vetoes a binding. Missing evidence gets no extra vote."""
    fields = {k: v for k, v in row.get("attrs", {}).items() if k in simulation.FIELDS and v}
    if not fields:
        return True
    library, name, suffix = model["model"]
    device, = [d for lib in doc["sch"].findall(".//schematic/libraries/library")
               if lib.get("name") == library and lib.get("urn", "") == model["part"].get("library_urn", "")
               for ds in lib.findall("devicesets/deviceset") if ds.get("name") == name
               for d in ds.findall("devices/device") if d.get("name", "") == suffix]
    declared = {}
    for attr in device.findall("technologies/technology/attribute"):
        tag = attr.get("name", "").upper()
        if tag in fields:
            if tag in declared:
                return False
            declared[tag] = attr.get("value", "").strip()
    return all(fields[k] == v for k, v in declared.items())


def _choices(doc, ref, offer, row, detail):
    packages, layers = geo.remnant._routes(doc)
    models = prior._models(doc, packages, ref[0], offer, row)
    detail["models"] = len(models)
    models = [m for m in models if _technology(doc, m, row)]
    detail["compatibleModels"] = len(models)
    if not models:
        return
    holes, free, transitions = _holes(doc, layers)
    obstacles = {side: list(base._blocks(doc, packages, side)) for side in ("1", "16")}
    disputed = geo.dl.disputed(doc)
    gaps = _contact_gaps(doc)
    detail["openNetworks"] = len(gaps)
    elements = [geo.xy(e) for e in doc["brd"].findall(".//elements/element")]
    physical = {}
    for index, page in enumerate(geo.old.loose._sheets(doc), 1):
        sheet = page["sch"].find(prior._SHEETS)
        drawing = geo.old._drawing(page)
        addresses = prior._addresses(sheet)
        symbols = [geo.xy(i) for i in sheet.findall("instances/instance")]
        for model in models:
            links = model["mapping"]
            for center, rot, a, b in geo.alternatives(drawing, [x[2] for x in links]):
                nets = a[0], b[0]
                if a[0] == b[0] or any(dist(x, center) < .15 for x in symbols):
                    continue
                paired = prior._paired_stubs(a, b, center)
                if not paired and not {a[2], b[2]} & {"wire", "junction", "direct"}:
                    continue
                if gaps.intersection(nets):
                    detail["blockedByOpen"] = True
                    continue
                contested = bool(disputed.intersection(nets))
                if contested and (a[2], b[2]) != ("wire", "wire"):
                    continue
                cache = id(model), nets
                if cache not in physical:
                    physical[cache] = list(_landings(
                        doc, model, nets, offer["position"], packages, layers, holes, free, obstacles))
                    if not physical[cache] and model["drilled"] and not offer["position"] and not contested:
                        physical[cache] = list(_holes_to_plane(doc, model, nets, holes, free, obstacles))
                for t, tr, pts, count, plane in physical[cache]:
                    if ((plane and (contested or paired)) or (paired and not count)
                            or any(dist(x, t) < .3 for x in elements)):
                        continue
                    bridge = sum(p in transitions for p in pts) if model["drilled"] else 0
                    site = tuple(sorted((x[3], x[0], q, addresses[x[1]]) for x, q in zip((a, b), pts)))
                    key = (index, model["model"], model["pkg"], model["part"].get("library_urn"),
                           t, tr.startswith("M"), center, site)
                    links_to_add = [(pin, pad, x[0], x[1]) for (pin, pad, *_), x in zip(links, (a, b))]
                    yield key, dict(model, ref=ref, nets=nets, links=links_to_add, center=center, rot=rot,
                                    t=t, tr=tr, plane=plane, contested=contested, leaves=count-bridge,
                                    sheet=index, segments=[list(addresses[x[1]]) for x in (a, b)],
                                    terminals=[a[2], b[2]], labelledPair=paired, transitions=bridge)


def _solve(data, bom, requested, info):
    _, _, doc = geo.analyze(data)
    info["sheetCount"] = len(doc["sch"].findall(prior._SHEETS))
    present = {node.get(attr, "").upper() for root in doc.values() for node in root.iter()
               for attr in (("name",) if node.tag in ("element", "part") else ("element", "part"))}
    missing = [r for r, row in bom.items() if base._MISSING.fullmatch(r)
               and r not in present and not row.get("dnp")]
    if not missing:
        return None, dict(info, reason="no missing fitted reference")
    if len(missing) != 1 or requested not in (None, missing[0]):
        return None, dict(info, reason="unresolved reference assignment")
    ref, = missing
    info["ref"] = ref
    row = bom[ref]
    offer = prior._offer(ref, row)
    if not offer or row.get("role") in {"trimmer", "other"} or row.get("trimmer"):
        return None, dict(info, reason="unsupported or conflicting assembly row")
    info.update(q=offer["q"], catalog=offer["catalog"], valueBasis=offer["basis"])
    networks = prior._topology(doc)
    choices = {}
    for key, slot in _choices(doc, ref, offer, row, info["jointEvidence"]):
        choices.setdefault(key, []).append(slot)
    exact = {k: family for k, family in choices.items() if not family[0]["plane"]}
    info["jointEvidence"].update(totalBindings=len(choices), tracedBindings=len(exact))
    if exact:
        choices = exact
    info.update(candidates=len(choices), sheetCandidates=sorted({key[0] for key in choices}))
    if len(choices) != 1:
        reason = "ambiguous binding" if choices else "no joint geometry"
        if not choices and info["jointEvidence"].get("blockedByOpen"):
            reason = "repair contacts and rescan"
        return None, dict(info, reason="competing sheets" if len(info["sheetCandidates"]) > 1 else reason)
    family, = choices.values()
    slot = min(family, key=lambda x: (x["rot"] not in ("R0", "R90"), x["rot"], x["tr"]))
    evidence = {k: slot[k] for k in ("segments", "terminals", "labelledPair", "transitions")}
    evidence.update(sharedNets=sum(networks[n.upper()] > 1 for n in slot["nets"]),
                    otherSheets=info["sheetCount"]-1)
    if offer["position"]:
        pos = row["placement"]
        evidence.update(faceConflicts=pos.get("conflicts", 0), anchors=pos["anchors"],
                        calibrated=bool(pos.get("transform")))
    info.update(sheet=slot["sheet"], sheetEvidence=evidence)
    value = geo.marked(Fraction(str(offer["q"])), ref[0])
    result = prior._assemble(doc, dict(slot, value=value))
    check = geo.analyze(result)[1].get(ref)
    if (not check or geo.dl.value(check) != offer["q"] or geo.dl.wires(check) != set(slot["nets"])
            or geo.verify_delta(data, result, ["lost:"+ref]) or not prior._local(data, result, info)):
        return None, dict(info, reason="inverse or electrical check failed")
    installed = {(p.get("library"), p.get("deviceset"), p.get("device", ""))
                 for p in doc["sch"].findall(".//parts/part")}
    ambiguous = not slot["part"].get("library_urn") and any(
        sum(lib.get("name") == slot["model"][0] for lib in root.findall(".//libraries/library")) != 1
        for root in doc.values())
    strict = not (slot["plane"] or slot["contested"] or ambiguous)
    info["jointEvidence"]["rectangular"] = bool(offer["position"] and not slot["drilled"])
    info["technology"] = pose_evidence(result, ref, row)
    info["metadataPreview"] = info["technology"]["status"] != "none"
    return result, dict(info, reason="assembly and joint geometry", materialized=True, strict=strict,
                        usedPlacement=bool(offer["position"]), libraryAmbiguous=ambiguous,
                        unusedModel=slot["model"] not in installed,
                        package=slot["pkg"], orientations=len(family),
                        **{k: slot[k] for k in ("plane", "drilled", "contested", "leaves")})


def propose(data, bom, ref=None):
    """Return at most one physical and schematic assignment over all flat sheets."""
    info = dict(materialized=False, candidates=0, ref=None, reason="", q=None, plane=False,
                drilled=False, contested=False, strict=False, unusedModel=False, catalog=False,
                usedPlacement=False, valueBasis="", libraryAmbiguous=False, sheet=None,
                sheetCount=0, sheetCandidates=[], sheetEvidence={},
                technology={}, metadataPreview=False, jointEvidence={"blockedByOpen": False})
    if not isinstance(data, dict) or set(data) != {"sch", "brd"} or not isinstance(bom, dict):
        return None, dict(info, reason="invalid input pair")
    if not bom:
        return None, dict(info, reason="no assembly evidence")
    try:
        return _solve(data, bom, ref, info)
    except _INVALID:
        return None, dict(info, reason="invalid or unsupported input")


def verified(data, copy, bom, ref=None):
    fresh, info = propose(data, bom, ref)
    return bool(info["materialized"] and fresh == copy and prior._local(data, copy, info))


def undo(data, copy, bom, ref=None):
    """Verify the entire delta and every unselected sheet before restoring original bytes."""
    if not verified(data, copy, bom, ref):
        raise ValueError("unverified sheet transaction")
    return dict(data)
