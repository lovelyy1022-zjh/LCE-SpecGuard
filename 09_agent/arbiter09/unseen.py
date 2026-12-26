"""Passive vacancy and rating evidence, independent of original labels and history."""
from collections import defaultdict
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"rescan09"))
import remnant
from geo_rebuild import anchors, alternatives, xy


def _sheets(doc):
    """Never match terminals across pages, even on a global net."""
    root = doc["sch"].find("drawing/schematic")
    for page in root.findall("sheets/sheet"):
        tree = ET.Element("eagle")
        sch = ET.SubElement(ET.SubElement(tree, "drawing"), "schematic")
        for tag in ("libraries", "parts"):
            sch.append(root.find(tag))
        ET.SubElement(sch, "sheets").append(page)
        yield dict(sch=tree, brd=doc["brd"])


def _spans(doc):
    # Include polarized or through-hole passives for audit only. Their pin
    # pitch is evidence of a vacancy, never permission to place or orient.
    spans = defaultdict(set)
    for lib in doc["sch"].findall(".//schematic/libraries/library"):
        symbols = {s.get("name"): s.findall("pin") for s in lib.findall("symbols/symbol")}
        for ds in lib.findall("devicesets/deviceset"):
            gates = ds.findall("gates/gate")
            k = ds.get("prefix")
            if k not in ("C","R") or len(gates) != 1:
                continue
            pins = symbols.get(gates[0].get("symbol"), [])
            if len(pins) == 2:
                x, y = xy(pins[0])
                u, v = xy(pins[1])
                if x == u or y == v:
                    spans[abs(x-u)+abs(y-v)].add(k)
    return spans


def _extensions(doc, existing):
    """Infer a possible missing branch without assuming a PCB ground plane contact."""
    spans = _spans(doc)
    names = {p.get("name") for p in doc["sch"].findall(".//parts/part") +
             doc["brd"].findall(".//elements/element")}
    occupied = {tuple(r["nets"]) for r in existing}
    _, layers = remnant._routes(doc)
    leaves = {n for pads in layers.values() for n, degree, _ in pads.values() if degree == 1}
    found = {}
    for sheet, page in enumerate(_sheets(doc)):
        left = remnant._terminals(page)
        for pitch, kinds in spans.items():
            for _, _, a, b in alternatives(left, [(0,0), (pitch,0)]):
                nets = tuple(sorted((a[0], b[0])))
                if a[0] == b[0] or nets in occupied or a[3] >= b[3]:
                    continue
                tags = {a[2], b[2]}
                orphan = [n for n, seg, _, _ in (a,b) if not seg.findall("pinref")
                          and seg.findall("wire") and seg.findall("label")]
                gap = len(kinds)==1 and remnant._reference(next(iter(kinds)), names)[1]=="interior"
                # Two deliberately labelled stubs are common in clean sheets.
                # An orphan label needs a second witness at exact library pitch.
                pair = a[2] == b[2] == "wire"
                live = bool(leaves.intersection(nets))
                suspect = ("stub" in tags and tags & {"wire","junction"} and
                           (live or gap) and (orphan or "wire" in tags or gap))
                if not (pair or suspect):
                    continue
                evidence = sorted([a[2],b[2]]) + ["embedded symbol pitch"]
                if orphan:
                    evidence.append("label without pin")
                if live:
                    evidence.append("shared copper leaf")
                if gap:
                    evidence.append("number gap")
                kind = next(iter(kinds)) if len(kinds)==1 else ""
                ref, basis = remnant._reference(kind,names) if kind else ("","ambiguous")
                if basis == "temporary":
                    ref = ""
                alarm = bool(ref and (gap or pair or (live and orphan)))
                found[sheet,a[3],b[3]] = dict(ref=ref, basis=basis, block=True, alarm=alarm,
                    evidence=evidence, nets=list(nets), slot=None)
    return [found[k] for k in sorted(found)]


def _masked(doc):
    """Project to geometry. Original device identities stay in a separate binder."""
    hidden = deepcopy(doc)
    table, replacements = {}, {}
    for i, lib in enumerate(hidden["sch"].findall(".//schematic/libraries/library")):
        for j, ds in enumerate(lib.findall("devicesets/deviceset")):
            if ds.get("prefix") not in ("R","C"):
                continue
            name = ds.get("name")
            alias = f"hidden-{i}-{j}" + ("-POL" if "POL" in name.upper() else "")
            if any(s.get("name")==alias for s in lib.findall("devicesets/deviceset")):
                raise ValueError("device alias collision")
            ds.set("name",alias)
            for d in ds.findall("description"):
                ds.remove(d)
            for z, dev in enumerate(ds.findall("devices/device")):
                token = lib.get("name"), alias, str(z)
                orig = lib.get("name"), name, dev.get("name","")
                table[token] = orig
                replacements.setdefault(orig,[]).append(token)
                dev.set("name",str(z))
                for attr in list(dev):
                    if attr.tag!="connects":
                        dev.remove(attr)
    for p in hidden["sch"].findall(".//parts/part"):
        key = p.get("library"),p.get("deviceset"),p.get("device","")
        if key in replacements:
            if len(replacements[key]) != 1:
                return None,None
            _, ds, dev = replacements[key][0]
            p.attrib.update(deviceset=ds,device=dev)
    # A supply symbol directly touching a missing pin can retain a label.
    # This projection is private; restore the exact original segment on bind.
    for seg in hidden["sch"].findall(".//nets/net/segment"):
        if not seg.findall("wire") and len(seg.findall("pinref"))==1:
            for label in seg.findall("label"):
                seg.remove(label)
    return hidden,table


def slots(doc):
    """Only paired surface-mount coordinates. Return alternatives, never pick a tie."""
    if len(doc["sch"].findall(".//sheets/sheet")) != 1:
        return []
    hidden, table = _masked(doc)
    if hidden is None:
        return []
    segments = dict(zip(hidden["sch"].findall(".//nets/net/segment"),
                        doc["sch"].findall(".//nets/net/segment"), strict=True))
    out = []
    for x in remnant.slots(hidden):
        model = table[x["model"]]
        x["part"].attrib.update(deviceset=model[1],device=model[2])
        links = [(k, pad, net, segments[seg]) for k,pad,net,seg in x["links"]]
        out.append(dict(x, links=links, model=model, fixed=None))
    return out


def scan(pair):
    doc = anchors.parse_pair(pair)
    existing = remnant._inspect(doc)[0]
    # Keep direct-contact hypotheses consistent with the masked geometry
    # projection. A dangling label alone does not qualify for this extension.
    if any(s.findall("label") and len(s.findall("pinref"))==1 and not s.findall("wire")
           for s in doc["sch"].findall(".//nets/net/segment")):
        hidden, _ = _masked(doc)
        if hidden is not None:
            extra, positions = remnant._inspect(hidden)
            for claim in extra:
                if not claim["slot"] or any(r["nets"]==claim["nets"] for r in existing):
                    continue
                matches = [x for x in positions if sorted(x["nets"])==claim["nets"]]
                if len(matches)==1:
                    claim["evidence"].append("labelled pin at direct contact")
                    existing.append(claim)
    return existing + _extensions(doc,existing)


_POWER = {"VCC","VDD","VCCIO","VDDIO","AVCC","VDDA","DVDD"}
_GROUND = {"GND","VSS","AGND","DGND","PGND","VSSA"}
_RESET = re.compile(r"(?:^|[^A-Z])(?:NRES|NRST|NRESET|RESETN|RESET|RST)(?:$|[^A-Z])")


def _witnesses(kind, nets, devices):
    """Relate terminals on the same IC, or match both ends of a two-device path."""
    witnesses = set()
    taps = defaultdict(list)
    for i, (_, _, pins) in enumerate(devices):
        for pin, n in pins:
            if n not in nets:
                continue
            pin = pin.upper()
            taps[n].append((i,pin))
            other = {p.upper() for p,m in pins if m in nets and m != n}
            if kind == "R":
                if _RESET.search(pin) and other & _POWER:
                    witnesses.add(("pullup","reset and supply"))
                if pin in {"SDA","SCL"} and other & _POWER and any(
                        p.upper()==("SCL" if pin=="SDA" else "SDA") and m not in nets for p,m in pins):
                    witnesses.add(("pullup","paired bus and supply"))
                if pin in {"IREF","RSET","ISET","ILIM"} and other & _GROUND:
                    witnesses.add(("pulldown","current program return"))
            elif kind=="C" and other & _GROUND and pin in {
                    "VCORE","VDDCORE","VCAP","VREGOUT","VREG_VOUT","VAUX","VDDCORE1"}:
                witnesses.add(("decoupling","local storage and return"))
    a,b = sorted(nets)
    for l,r in ((a,b),(b,a)):
        for i, x in taps[l]:
            for j, y in taps[r]:
                if i == j:
                    continue
                if kind=="R" and ((x in {"USB_DP","USB_D+"} and y in {"D+","DP"}) or
                                  (x in {"USB_DM","USB_D-"} and y in {"D-","DM"})):
                    witnesses.add(("series","same polarity USB path"))
                if kind=="C" and _RESET.search(x) and y in {"DTR","DTR#","RTS","RTS#"}:
                    witnesses.add(("coupling","reset and modem control"))
    return witnesses


def rating(ref, part, facts, guess, others, options):
    """Propose ohms or pF. Neither library identity nor installed markings vote here."""
    if len(options)!=1 or not guess or not others:
        return None,"ambiguous slot or missing estimate"
    slot, = options
    kind = part["kind"]
    nets = {n for n,_ in part["pads"].values()}
    if (ref[:1]!=kind or len(nets)!=2 or slot["kind"]!=kind or slot["ref"]!=ref
            or slot["pkg"]!=part["pkg"] or set(slot["nets"])!=nets):
        return None,"unmatched branch"
    first = [o for o in others if o[3]=="first"]
    if len(first)!=1 or guess["basis"]!="device_function" or first[0][2]!="pin":
        return None,"no paired pin readings"
    value, role, _, _ = first[0]
    q = Fraction(str(guess["preferred"]))
    if not (0 < q <= 10**12 and q==value and guess["low"]<=q<=guess["high"]
            and role==guess["role"]):
        return None,"masked disagreement"
    proof = _witnesses(kind,nets,facts["devices"])
    if len(proof)!=1 or next(iter(proof))[0]!=role:
        return None,"missing or competing terminal evidence"
    return q,next(iter(proof))[1]
