"""Independent on-disk acceptance. Inputs are the damaged and edited pairs only."""
from collections import Counter, defaultdict
from pathlib import Path
import math
import re
import sys
from xml.etree.ElementTree import ParseError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "function09"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "recover09"))
from recover import (parse_pair, electrical_data, connectivity, features, rail,
                     geometry)
from eagle_spice import quantity, gaps, points
from residual import pose, xy


def nominal(kind, device):
    # Include qualified families such as 4.7KOHM-1/10W-1%(0603).
    suffix = r"([kK]?)OHM" if kind == "R" else r"([pPnNuUµ])F"
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)"+suffix+r"(?:[-_ (].*)?", device)
    return quantity(m[1]+m[2].lower()) if m else None


def electrical(info, blocks, concerns):
    caps = []
    for ref, item in info.items():
        kind = item["kind"]
        if kind not in ("R", "C"):
            continue
        v = quantity(item["value"])
        expected = nominal(kind, item["device"])
        if expected and (v is None or not math.isclose(v, expected, rel_tol=1e-6)):
            blocks.add("fixed library mismatch:"+ref)
        nodes = item["nodes"]
        if kind != "C" or not v or len(nodes) != 2 or expected:
            continue
        supply = next((n for n in nodes if rail(n)), None)
        if supply and any(rail(n) == 0 for n in nodes):
            caps.append((ref, supply, v, item["pkg"]))
    # Screening hypotheses only. No load profile or target impedance is known.
    for ref, supply, v, pkg in caps:
        if v < .005 * 100e-9 / .1:
            concerns.add("limited local charge:"+ref)
        elif (re.search("0805|1206|1210", pkg) and v < .020 * 5e-6 / .2
              and any("0603" in k and x <= v for _, _, x, k in caps)
              and not any(n == supply and x >= .5e-6 for _, n, x, _ in caps)):
            concerns.add("small bulk candidate:"+ref)


def orphan_evidence(doc, parts, blocks, concerns):
    # Pin-only supply symbols have no wire endpoints to inspect. Use physical
    # connection points and compare distances with the chip's embedded symbols.
    libs = {x.get("name"): x for x in doc["sch"].findall(".//schematic/libraries/library")}
    symbols = {(name,s.get("name")):s for name,lib in libs.items()
               for s in lib.findall("symbols/symbol")}
    devices = {(name,d.get("name")):d for name,lib in libs.items()
               for d in lib.findall("devicesets/deviceset")}
    pitches = set()
    for (name,_),d in devices.items():
        if d.get("prefix") == "C":
            for g in d.findall("gates/gate"):
                pins = symbols[name,g.get("symbol")].findall("pin")
                if len(pins) == 2:
                    pitches.add(round(math.dist(*map(xy, pins)), 4))
    for sheet in doc["sch"].findall(".//sheets/sheet"):
        instances = {(s.get("part"),s.get("gate")):s for s in sheet.findall("instances/instance")}
        floats = []
        for n in sheet.findall("nets/net"):
            name = n.get("name")
            for seg in n.findall("segment"):
                pins = seg.findall("pinref")
                wires = seg.findall("wire")
                if not pins and wires:
                    if seg.find("label") is None or len(wires) > 1:
                        blocks.add("branch without pins:"+name)
                    else:
                        concerns.add("label without pins:"+name)
                if len(pins) != 1 or wires or seg.find("label") is not None or rail(name) is None:
                    continue
                ref, gate = pins[0].get("part"), pins[0].get("gate")
                part, inst = parts[ref], instances.get((ref,gate))
                lib = part.get("library")
                d = devices[lib,part.get("deviceset")]
                if inst is None or any(dev.get("package") for dev in d.findall("devices/device")):
                    continue
                for g in d.findall("gates/gate"):
                    if g.get("name") == gate:
                        pin = symbols[lib,g.get("symbol")].findall("pin")
                        if len(pin) == 1:
                            floats.append((name,pose(xy(pin[0]),inst,xy(inst))))
        for n, a in floats:
            for m, b in floats:
                if rail(n) and rail(m) == 0 and (a[0] == b[0] or a[1] == b[1]):
                    if round(math.dist(a, b), 4) in pitches:
                        blocks.add("isolated supply pair at capacitor pitch:"+n)


def wire_key(w, ends=None):
    return (tuple(sorted(ends or points(w))),
            tuple(sorted((k,v) for k,v in w.attrib.items() if k not in ("x1","y1","x2","y2"))))


def trace_check(old, new, blocks):
    for name, net in new.items():
        if name not in old:
            blocks.add("new signal:"+name)
            continue
        before = Counter(wire_key(w) for w in old[name].findall("wire"))
        after = Counter(wire_key(w) for w in net.findall("wire"))
        for w, u, a, d in gaps(old[name]) if before != after else ():
            left,right,joined = wire_key(w),wire_key(u),wire_key(w,(a,d))
            if before[left] and before[right] and after[joined] > before[joined] and left[1] == right[1]:
                before[left] -= 1
                before[right] -= 1
                before[joined] += 1
        if before != after:
            blocks.add("unexplained trace edit:"+name)
        if next(iter(gaps(net)),None) is not None:
            blocks.add("trace discontinuity:"+name)


def immutable(doc, added, changed, contact_edits):
    # Mask just authorized differences. Preserve all libraries, geometry,
    # placements, labels, parts without pins and contacts outside the edits.
    fields = {"part":"name","instance":"part","element":"name","pinref":"part","contactref":"element"}
    for k in ('sch','brd'):
        root = doc[k]
        for node in root.iter():
            ref = node.get(fields.get(node.tag, ""))
            if ref in changed and node.tag in ("part","element"):
                node.attrib.pop("value", None)
            if node.tag in ("parts","instances","elements","segment","signal"):
                for child in list(node):
                    if child.tag in fields and child.get(fields[child.tag]) in added:
                        node.remove(child)
                    elif node.tag == "signal" and (child.tag == "wire" or
                        (child.tag == "contactref" and (child.get("element"),child.get("pad")) in contact_edits)):
                        node.remove(child)
        yield [(n.tag,n.attrib,len(n),(n.text or "").strip(),(n.tail or "").strip()) for n in root.iter()]



def changed_authorized(ref, old, parts, elems):
    """Only a fixed library value or two independent unchanged product peers."""
    kind = ref[0]
    val = quantity(parts[ref].get("value"))
    if not val:
        return False
    expected = nominal(kind, parts[ref].get("deviceset", ""))
    if expected:
        return math.isclose(val, expected, rel_tol=1e-6)
    def code(e):
        values = {(a.get("value") or "").strip() for a in e.findall("attribute")
                  if (a.get("name") or "").upper() in
                  ("PROD_ID", "MPN", "LCSC", "MANUFACTURER_PART_NUMBER")}
        return next(iter(values)) if len(values) == 1 else ""
    product = code(elems[ref])
    if len(product) < 4 or not re.search(r"\d", product):
        return False
    support = []
    for r,e in elems.items():
        if (r != ref and r in old and r in parts and r.startswith(kind) and
                e.get("package") == elems[ref].get("package") and code(e) == product):
            support.append(quantity(old[r].get("value")) == val == quantity(parts[r].get("value")))
    return len(support) >= 2 and all(support)


def physical_addition(doc, ref, parts, elems, nets, want):
    """Both contact centers need copper. Direct schematic terminals must also match their pin and net."""
    inst = doc["sch"].findall(".//instances/instance")
    symbol, = [i for i in inst if i.get("part") == ref]
    foot = elems[ref]
    links = geometry(doc, parts[ref], symbol, foot)
    if len(links) != 2 or len({want[ref,pad] for pin,pad,ds,dt in links}) != 2:
        return False
    def touches(obj, location):
        return any(math.dist(p, location) < .0002 for w in obj.findall("wire") for p in points(w))
    for pin, pad, ds, dt in links:
        name = want[ref,pad]
        if not touches(nets[name], pose(dt, foot, xy(foot))):
            return False
        seg, = [s for net in doc["sch"].findall(".//nets/net") if net.get("name") == name
                for s in net.findall("segment") if any(p.get("part")==ref and p.get("pin")==pin
                                                       for p in s.findall("pinref"))]
        loc = pose(ds, symbol, xy(symbol))
        if touches(seg, loc):
            continue
        if seg.find("wire") is not None or seg.find("label") is not None:
            return False
        peer, = [p for p in seg.findall("pinref") if p.get("part") != ref]
        r,g = peer.get("part"), peer.get("gate")
        other, = [i for i in inst if i.get("part")==r and i.get("gate")==g]
        lib, = [l for l in doc["sch"].findall(".//schematic/libraries/library")
                if l.get("name")==parts[r].get("library")]
        dev, = [d for d in lib.findall("devicesets/deviceset")
                if d.get("name")==parts[r].get("deviceset")]
        if r in elems:
            # A directly abutting component pin needs a matching physical contact.
            device, = [x for x in dev.findall("devices/device") if x.get("name")==parts[r].get("device")]
            conn, = [x for x in device.findall("connects/connect")
                     if x.get("gate")==g and x.get("pin")==peer.get("pin")]
            if device.get("package")!=elems[r].get("package") or want.get((r,conn.get("pad")))!=name:
                return False
        elif rail(name) is None or any(x.get("package") for x in dev.findall("devices/device")):
            return False
        gate, = [v for v in dev.findall("gates/gate") if v.get("name")==g]
        shape, = [v for v in lib.findall("symbols/symbol") if v.get("name")==gate.get("symbol")]
        terminal, = [v for v in shape.findall("pin") if v.get("name")==peer.get("pin")]
        if terminal.get("name") != peer.get("pin") or pose(xy(terminal), other, xy(other)) != loc:
            return False
    return True

def inspect(damaged, saved, cards):
    """No diagnostic state or gold reference is consumed. cards is reserved for caller compatibility."""
    blocks, concerns = set(), set()
    try:
        original, now = (electrical_data(parse_pair(x)) for x in (damaged,saved))
        a,b,old_nets,old_want,old_actual,_ = connectivity(original)
        parts,elems,nets,want,actual,_ = connectivity(now)
        added = parts.keys()-a.keys()
        if (not parts or not elems or not want or added != elems.keys()-b.keys() or
                not a.keys() <= parts.keys() or not b.keys() <= elems.keys() or
                any(not re.fullmatch("[RC][0-9]+",r) for r in added)):
            blocks.add("part inventory drift")
        edits = set()
        for key in want.keys() | actual.keys():
            names = [n for n,_ in actual[key]]
            if names != [want.get(key)]:
                blocks.add("contact mismatch:"+".".join(key))
            if names != [n for n,_ in old_actual.get(key,())]:
                edits.add(key)
            if key[0] not in added and want.get(key) != old_want.get(key):
                blocks.add("schematic net drift:"+".".join(key))
        for r in added:
            if not physical_addition(now,r,parts,elems,nets,want):
                blocks.add("new terminal lacks physical support:"+r)
        changed = set()
        for ref in parts.keys() & elems.keys():
            value = parts[ref].get("value")
            if value and value != elems[ref].get("value"):
                blocks.add("value mismatch:"+ref)
            if ref in a and ref in b:
                if a[ref].get("value") != value:
                    if not re.fullmatch("[RC][0-9]+",ref) or not changed_authorized(ref,a,parts,elems):
                        blocks.add("unsupported change:"+ref)
                    changed.add(ref)
                if b[ref].get("value") != elems[ref].get("value") and value:
                    changed.add(ref)
        if not {r for r,pad in want} <= elems.keys():
            blocks.add("missing footprint")
        trace_check(old_nets,nets,blocks)
        electrical(features(now),blocks,concerns)
        orphan_evidence(now,parts,blocks,concerns)
        if any(left != right for left,right in zip(immutable(original,added,changed,edits),
                                                    immutable(now,added,changed,edits),strict=True)):
            blocks.add("collateral XML edit")
    except (ValueError, KeyError, StopIteration, ArithmeticError, IndexError,
            TypeError, AttributeError, ParseError, RecursionError):
        blocks.add("unverifiable pair")
    return {"blocks":sorted(blocks),"concerns":sorted(concerns)}
