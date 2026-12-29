"""Development replay only. Keep every alternative, never declare a board released."""
from fractions import Fraction
from math import dist, isfinite, radians, tan
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from proof09.shape import shape_proof as eng
from proof09.proof_delta import conserved

joint = eng.joint
geo, prior, base = joint.geo, joint.prior, joint.base


def _clearance(doc, net, point, pad, obstacles):
    """Use a chord plus sagitta, so remote arcs are bounded locally."""
    radius = (float(pad.get("diameter", 0))/2 or float(pad.attrib["drill"])/2+.2) + .12
    if any(dist(point, p) <= radius+r for items in obstacles.values() for p, r in items):
        return False
    for signal in doc["brd"].findall(".//signals/signal"):
        if signal.get("name") == net:
            continue
        for wire in signal.findall("wire"):
            if not 1 <= int(wire.get("layer")) <= 16:
                continue
            a, b = geo.remnant._vertices(wire)
            angle = abs(float(wire.get("curve", 0)))
            width = float(wire.get("width", 0))
            if (not all(isfinite(v) for v in (*a, *b, width, angle))
                    or width < 0 or angle > 180 or (a == b and angle)):
                return False
            limit = radius + width/2 + dist(a, b)/2*tan(radians(angle)/4)
            if geo.old.vacancy._edge(point, a, b) <= limit:
                return False
    return True


def _capacitor(doc, packages, offer, row):
    """Bind a named polar through-hole device to both signed library maps."""
    label = (row.get("device") or "").upper()
    if not label or offer["position"] or not re.match(r"CPOL[-_]", label):
        return
    for lib in doc["sch"].findall(".//schematic/libraries/library"):
        name = lib.attrib["name"]
        owners = [l for l in doc["brd"].findall(".//board/libraries/library") if l.get("name") == name]
        if len(owners) != 1 or owners[0].get("urn") != lib.get("urn"):
            continue
        for ds in lib.findall("devicesets/deviceset"):
            if ds.get("prefix") != "C" or not ds.get("name", "").upper().startswith("CPOL"):
                continue
            for dev in ds.findall("devices/device"):
                pkg = dev.get("package", "")
                code = (name, ds.attrib["name"], dev.get("name", ""))
                if pkg.upper() != offer["package"] or "".join(code[1:]).upper() != label:
                    continue
                if not base._tech("C", offer, code, dev):
                    continue
                gate, = ds.findall("gates/gate")
                symbol, = [s for s in lib.findall("symbols/symbol") if s.attrib["name"] == gate.get("symbol")]
                footprint, = packages[name, pkg]
                pins = {p.get("name"): p for p in symbol.findall("pin")}
                pads = {p.get("name"): p for p in footprint.findall("pad")}
                links = dev.findall("connects/connect")
                if (len(symbol.findall("pin")) != 2 or len(footprint.findall("pad")) != 2 or len(links) != 2
                        or set(pins) != {"+", "-"} or set(pads) != set(pins)
                        or any(p.get("direction") != "pas" for p in pins.values())
                        or not all(geo.thru._valid_pad(p) for p in pads.values())
                        or any(p.tag in ("via", "smd", "hole", "polygon")
                               or p.get("layer") in ("1", "16") for p in footprint)
                        or {(t.get("gate"), t.get("pin"), t.get("pad")) for t in links}
                        != {(gate.get("name"), k, k) for k in pins}):
                    continue
                attrs = {"library": name}
                if lib.get("urn"):
                    attrs.update(library_urn=lib.attrib["urn"])
                versions = dev.findall("package3dinstances/package3dinstance")
                if versions:
                    version, = versions
                    attrs["package3d_urn"] = version.attrib["package3d_urn"]
                model = dict(model=code, kind="C", pkg=pkg, drilled=True, pads=pads,
                             mapping=[(k, k, geo.xy(pins[k]), geo.xy(pads[k])) for k in ("+", "-")],
                             part=ET.Element("part", deviceset=code[1], device=code[2], **attrs),
                             element=ET.Element("element", package=pkg, **attrs),
                             inst=ET.Element("instance", gate=gate.attrib["name"]))
                if joint._technology(doc, model, row):
                    yield model


def _tails(doc, pos, live, net):
    """Count only a single straight lead arriving axially from outside the body."""
    wires = [wire for signal in doc["brd"].findall(".//signals/signal") if signal.get("name") == net
             for wire in signal.findall("wire") if live in geo.remnant._vertices(wire)]
    if len(wires) != 1 or float(wires[0].get("curve", 0)):
        return False
    start, = [x for x in geo.remnant._vertices(wires[0]) if x != live]
    return abs(dist(start, live)+dist(live, pos)-dist(start, pos)) < 1e-7


def _polar_slots(doc, ref, row, offer, packages, layers):
    models = list(_capacitor(doc, packages, offer, row))
    if not models:
        return
    obstacles = {side: list(base._blocks(doc, packages, side)) for side in ("1", "16")}
    holes, _, _ = joint._holes(doc, layers)
    disputed = geo.dl.disputed(doc) | joint._contact_gaps(doc)
    for idx, page in enumerate(geo.old.loose._sheets(doc), 1):
        terminals = eng._drawing(page)
        sheet = page["sch"].find(prior._SHEETS)
        addresses = prior._addresses(sheet)
        for model in models:
            links = model["mapping"]
            for center, rot, a, b in geo.alternatives(terminals, [x[2] for x in links]):
                nets = a[0], b[0]
                if (not re.fullmatch(r"\+?(?:VCC|VDD|[1-9]\d?V\d?|V[1-9]\d?P\d)", a[0], re.I)
                        or b[0].upper() not in ("GND", "AGND", "DGND") or disputed.intersection(nets)
                        or not (prior._paired_stubs(a, b, center) or a[2] == b[2] == "wire")
                        or any(dist(geo.xy(i), center) < .15 for i in sheet.findall("instances/instance"))):
                    continue
                free = lambda net, p, pad: _clearance(doc, net, p, pad, obstacles)
                for loc, tr, points, _, _ in joint._holes_to_plane(doc, model, nets, holes, free, obstacles):
                    if any(dist(geo.xy(e), loc) < .3 for e in doc["brd"].findall(".//elements/element")):
                        continue
                    add = [(k, pad, x[0], x[1]) for (k, pad, *_), x in zip(links, (a, b))]
                    yield dict(model, ref=ref, nets=nets, links=add, t=loc, tr=tr, center=center, rot=rot,
                               sheet=idx, plane=True, contested=False, terminals=[a[2], b[2]],
                               segments=[list(addresses[t[1]]) for t in (a, b)],
                               axial=_tails(doc, points[1], points[0], nets[0]))


def _rank(doc, slot, packages):
    """A layout convention can rank review copies, never certify their orientation."""
    if slot.get("plane"):
        return "aligned positive trace" if slot.get("axial") else ""
    if slot["drilled"] and slot["kind"] == "R" and eng._invariant(slot):
        shape, = packages[slot["model"][0], slot["pkg"]]
        labels = [t for t in shape.findall("text") if (t.text or "").upper() in (">NAME", ">VALUE")]
        if len(labels) == 2 and {n.text.upper() for n in labels} == {">NAME", ">VALUE"}:
            turns = [joint._rotation(x) for x in labels]
            if all(not mirror and (turn+int(slot["tr"][1:])) % 360 == 0 for mirror, turn in turns):
                return "upright axial legend"
    if slot["kind"] == "C":
        sheet = doc["sch"].findall(prior._SHEETS)[slot["sheet"]-1]
        peers = [inst.get("rot", "R0") for inst in sheet.findall("instances/instance")
                 if re.fullmatch(r"C\d+", inst.get("part", ""))]
        angle = int(slot["rot"][1:]) % 180
        same = [rot for rot in peers if re.fullmatch(r"R(?:0|90|180|270)", rot)
                and int(rot[1:]) % 180 == angle]
        if len(same) >= 3 and set(same) == {slot["rot"]}:
            return "same-sheet direction"
    return ""


def _materialize(pair, doc, slot, offer, row):
    ref = slot["ref"]
    value = geo.marked(Fraction(str(offer["q"])), ref[0])
    geometric = prior._assemble(doc, dict(slot, value=value))
    project = geo.analyze(geometric)[1].get(ref)
    proof = dict(ref=ref, sheet=slot["sheet"], sheetEvidence=dict(segments=slot["segments"]))
    if (not project or geo.dl.value(project) != offer["q"] or geo.dl.wires(project) != set(slot["nets"])
            or not prior._local(pair, geometric, proof) or geo.verify_delta(pair, geometric, ["lost:"+ref])):
        return None
    copy, status = eng.restore(geometric, ref, row)
    if status != "none" and (status != "semantic" or not eng.validate(geometric, copy, ref, row)):
        return None
    if not conserved(pair, copy, ["lost:"+ref]):
        return None
    return copy


def preview(pair, bill, ref):
    info = dict(approved=False, selected=None, choices=[], reason="insufficient evidence")
    try:
        _, legacy = eng.propose(pair, bill, ref)
        if legacy["ref"] != ref or legacy["reason"] not in (
                "no joint geometry", "assembly and joint geometry", "ambiguous binding"):
            return None, info
        row = bill[ref]
        offer = prior._offer(ref, row)
        if not offer or row.get("role", "passive") != "passive" or row.get("trimmer"):
            return None, info
        doc = geo.analyze(pair)[2]
        prior._topology(doc)
        packages, layers = geo.remnant._routes(doc)
        choices = [s for _, s in joint._choices(doc, ref, offer, row, {}) if not s["plane"]
                   and (not s["contested"] or s["terminals"] == ["wire", "wire"])]
        if not choices and ref.startswith("C"):
            choices = list(_polar_slots(doc, ref, row, offer, packages, layers))
        if len(choices) < 2 and not any(s.get("axial") for s in choices):
            return None, info
        info["choices"] = [dict(orientation=_rank(doc, s, packages), sheet=s["sheet"],
                                board=s["t"], placement=s["tr"], schematic=s["center"],
                                symbolRotation=s["rot"], package=s["pkg"], nets=s["nets"],
                                projected=s["plane"], disputed=s["contested"]) for s in choices]
        identities = {(s["sheet"], s["model"], s["pkg"],
                       tuple(sorted(zip(s["nets"], map(tuple, s["segments"])))), s["plane"],
                       s["t"] if not s["plane"] else None) for s in choices}
        winners = [i for i, record in enumerate(info["choices"]) if record["orientation"]]
        if len(identities) != 1 or len(winners) != 1:
            return None, dict(info, reason="ambiguous sites or direction")
        winner, = winners
        copy = _materialize(pair, doc, choices[winner], offer, row)
        if copy:
            return copy, dict(info, selected=winner, reason=info["choices"][winner]["orientation"])
        return None, dict(info, reason="inverse or metadata check failed")
    except joint._INVALID:
        return None, dict(info, reason="invalid binding")


def undo(before, saved, bill, ref):
    expected, _ = preview(before, bill, ref)
    if not expected or expected != saved or not conserved(before, saved, ["lost:"+ref]):
        raise ValueError("unverified review copy")
    return dict(before)
