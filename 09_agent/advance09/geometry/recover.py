"""Sheet-local EAGLE geometry with whole-project assignment and inverse checks.

Inputs contain only the damaged pair and version-bound manufacturing evidence.
Simulation metadata and the final release decision belong to later stages.
"""
from collections import Counter
from copy import deepcopy
from fractions import Fraction
from math import dist, isfinite
import re
from xml.etree import ElementTree as ET

from staged09.rebuild import bom_geometry as base

geo = base.geo
_SHEETS = "./drawing/schematic/sheets/sheet"


def _unique(nodes, key):
    ids = [key(node) for node in nodes]
    if len(ids) != len(set(ids)) or any(not k for k in ids):
        raise ValueError("missing or duplicate EAGLE identity")
    return set(ids)


def _topology(doc):
    root = doc["sch"]
    sheets = root.findall(_SHEETS)
    if (not sheets or len(sheets) != len(root.findall(".//sheets/sheet"))
            or root.find(".//moduleinst") is not None):
        raise ValueError("unsupported sheet hierarchy")
    _unique(root.findall(".//parts/part"), lambda x: x.get("name", "").upper())
    _unique(doc["brd"].findall(".//elements/element"), lambda x: x.get("name", "").upper())
    _unique(doc["brd"].findall(".//signals/signal"), lambda x: x.get("name", "").upper())
    instances = set()
    networks = Counter()
    for page in sheets:
        nets = _unique(page.findall("nets/net"), lambda x: x.get("name", "").upper())
        networks.update(nets)
        if len(page.findall("instances")) != 1:
            raise ValueError("ambiguous instance container")
        gates = _unique(page.findall("instances/instance"), _gate)
        if instances & gates:
            raise ValueError("gate on multiple sheets")
        instances.update(gates)
        pins = page.findall("nets/net/segment/pinref")
        if any(_gate(pin) not in gates for pin in pins):
            raise ValueError("pin connected outside its own sheet")
        _unique(pins, lambda p: (*_gate(p), p.get("pin", "")))
    return networks


def _gate(x):
    return x.attrib["part"].upper(), x.attrib["gate"].upper()


def _offer(ref, row):
    """Adapt only a verified registration. Do not weaken the legacy conflict veto."""
    pos = row.get("placement")
    if pos is None:
        return base._offer(ref, row)
    anchors, conflicts = pos.get("anchors"), pos.get("conflicts", 0)
    if (pos.get("strong") is not True or pos.get("unit") != "mm" or pos.get("reason")
            or type(anchors) is not int or type(conflicts) is not int or conflicts < 0
            or anchors < max(3, 4*conflicts)):
        return
    if "transform" not in pos and "localConflict" not in pos:
        return base._offer(ref, row)
    frame = pos.get("transform")
    if (pos.get("localConflict") is not False or not isinstance(frame, dict)
            or set(frame) != {"angle", "dx", "dy"}
            or any(type(x) not in (int, float) or not isfinite(x) for x in frame.values())
            or abs(frame["angle"]) > 180):
        return
    # Coordinates are already in the board's frame. The remaining outliers
    # belong to other references, so pass only the local conflict count.
    checked = dict(pos, conflicts=0, faceConflicts=conflicts)
    return base._offer(ref, dict(row, placement=checked))


def _models(doc, packages, kind, offer, row):
    # Use the EAGLE device identifier, when present, to separate library
    # alternatives such as an ordinary resistor and a thermistor.
    models = list(base._models(doc, packages, kind, offer))
    device = (row.get("device") or "").strip().upper()
    matches = [m for m in models if "".join(m["model"][1:]).upper() == device]
    if device and re.match(r"[RC](?:[-_](?:US|EU|NTC|PTC)|[RC]\d)", device) and not matches:
        return []
    return [m for m in (matches or models) if not re.search(
        r"(?:^|[^A-Z])(?:NTC|PTC|LDR|MOV|VARISTOR)(?:$|[^A-Z])", m["model"][1], re.I)]


def _through(doc, layers):
    """A removed plated lead can leave two coincident ends on opposite faces."""
    _, holes, free = geo.thru._copper(doc)
    transitions = set()
    for pt, (net, degree, _, faces) in holes.items():
        if set(faces) != {"1", "16"}:
            continue
        # Ordinary bends have no change of face. Occupied pads/vias have
        # already been removed by _routes. Keep the drill clearance check.
        if any(layers[face][pt][1] == 1 for face in faces):
            transitions.add(pt)
            holes[pt] = net, 1, pt, faces
    return holes, free, transitions


def _outward(tip, center):
    _, segment, _, pt = tip
    if any(geo.xy(n) == pt for n in segment.findall("label")):
        return False
    other = []
    for wire in segment.findall("wire"):
        ends = geo.remnant._vertices(wire)
        if pt in ends and not float(wire.get("curve", 0)):
            other.append(ends[1] if ends[0] == pt else ends[0])
    if len(other) != 1:
        return False
    dx, dy = (x-y for x, y in zip(other[0], pt))
    ax, ay = (x-y for x, y in zip(pt, center))
    return abs(dx*ay-dy*ax) < 1e-8 and dx*ax+dy*ay > 0


def _paired_stubs(a, b, center):
    # Two ordinary net labels are not sufficient. Require one pinless fragment,
    # an anchored opposite segment, axial tails and matching independent copper.
    return (a[2] == b[2] == "stub" and
            (a[1].find("pinref") is None) != (b[1].find("pinref") is None) and
            _outward(a, center) and _outward(b, center))


def _addresses(sheet):
    return {seg: (i, j) for i, net in enumerate(sheet.findall("nets/net"), 1)
            for j, seg in enumerate(net.findall("segment"), 1)}


def _choices(doc, ref, offer, row):
    packages, layers = geo.remnant._routes(doc)
    models = _models(doc, packages, ref[0], offer, row)
    if not models:
        return
    holes, free, transitions = _through(doc, layers)
    obstacles = {side: list(base._blocks(doc, packages, side)) for side in ("1", "16")}
    disputed = geo.dl.disputed(doc)
    elements = [geo.xy(e) for e in doc["brd"].findall(".//elements/element")]
    physical = {}
    for index, page in enumerate(geo.old.loose._sheets(doc), 1):
        sheet = page["sch"].find(_SHEETS)
        drawing = geo.old._drawing(page)
        addresses = _addresses(sheet)
        symbols = [geo.xy(i) for i in sheet.findall("instances/instance")]
        for model in models:
            links = model["mapping"]
            for center, rot, a, b in geo.alternatives(drawing, [x[2] for x in links]):
                nets = a[0], b[0]
                if a[0] == b[0] or any(dist(x, center) < .15 for x in symbols):
                    continue
                paired = _paired_stubs(a, b, center)
                if not paired and not {a[2], b[2]} & {"wire", "junction", "direct"}:
                    continue
                contested = bool(disputed.intersection(nets))
                if contested and (a[2], b[2]) != ("wire", "wire"):
                    continue
                cache = id(model), nets
                if cache not in physical:
                    physical[cache] = list(base._physical(
                        doc, model, nets, offer["position"], packages, layers, holes, free, obstacles))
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


def _assemble(doc, slot):
    # A shared deepcopy binds each new pin to exactly its own segment. The
    # projection reuses that sheet's nodes and does not reorder the document.
    result, addition = deepcopy((doc, slot))
    for number, page in enumerate(geo.old.loose._sheets(result), 1):
        if number == slot["sheet"]:
            geo.gate.insert(page, addition)
            return geo.gate.serial(result)
    raise ValueError("unavailable sheet")


def _local(data, result, info):
    old = ET.fromstring(data["sch"]).findall(_SHEETS)
    new = ET.fromstring(result["sch"]).findall(_SHEETS)
    ref = info["ref"]
    if len(old) != len(new) or not 1 <= info["sheet"] <= len(new):
        return False
    for number, (left, right) in enumerate(zip(old, new), 1):
        if number != info["sheet"]:
            if ET.tostring(left) != ET.tostring(right):
                return False
            continue
        instances = [n for n in right.findall("instances/instance") if n.get("part") == ref]
        locations = [list(addr) for seg, addr in _addresses(right).items()
                     for pin in seg.findall("pinref") if pin.get("part") == ref]
        if len(instances) != 1 or sorted(locations) != sorted(info["sheetEvidence"]["segments"]):
            return False
    return base._inverse(data, result, ref)


def _solve(data, bom, requested, info):
    _, _, doc = geo.analyze(data)
    info["sheetCount"] = len(doc["sch"].findall(_SHEETS))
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
    offer = _offer(ref, row)
    if not offer or row.get("role") in {"trimmer", "other"} or row.get("trimmer"):
        return None, dict(info, reason="unsupported or conflicting assembly row")
    info.update(q=offer["q"], catalog=offer["catalog"], valueBasis=offer["basis"])
    networks = _topology(doc)
    choices = {}
    for key, slot in _choices(doc, ref, offer, row):
        choices.setdefault(key, []).append(slot)
    info.update(candidates=len(choices), sheetCandidates=sorted({key[0] for key in choices}))
    if len(choices) != 1:
        reason = "ambiguous binding" if choices else "no joint geometry"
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
    result = _assemble(doc, dict(slot, value=value))
    check = geo.analyze(result)[1].get(ref)
    if (not check or geo.dl.value(check) != offer["q"] or geo.dl.wires(check) != set(slot["nets"])
            or geo.verify_delta(data, result, ["lost:"+ref]) or not _local(data, result, info)):
        return None, dict(info, reason="inverse or electrical check failed")
    installed = {(p.get("library"), p.get("deviceset"), p.get("device", ""))
                 for p in doc["sch"].findall(".//parts/part")}
    ambiguous = not slot["part"].get("library_urn") and any(
        sum(lib.get("name") == slot["model"][0] for lib in root.findall(".//libraries/library")) != 1
        for root in doc.values())
    strict = not (slot["plane"] or slot["contested"] or ambiguous)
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
                sheetCount=0, sheetCandidates=[], sheetEvidence={})
    if not isinstance(data, dict) or set(data) != {"sch", "brd"} or not isinstance(bom, dict):
        return None, dict(info, reason="invalid input pair")
    if not bom:
        return None, dict(info, reason="no assembly evidence")
    try:
        return _solve(data, bom, ref, info)
    except (ValueError, TypeError, IndexError, KeyError, AttributeError, ArithmeticError, ET.ParseError,
            StopIteration):
        return None, dict(info, reason="invalid or unsupported input")


def verified(data, copy, bom, ref=None):
    fresh, info = propose(data, bom, ref)
    return bool(info["materialized"] and fresh == copy and _local(data, copy, info))


def undo(data, copy, bom, ref=None):
    """Verify the entire delta and every unselected sheet before restoring original bytes."""
    if not verified(data, copy, bom, ref):
        raise ValueError("unverified sheet transaction")
    return dict(data)
