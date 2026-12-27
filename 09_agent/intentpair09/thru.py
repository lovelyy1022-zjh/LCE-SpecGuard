"""Through-hole hypotheses from the current EAGLE pair, without a BOM or clean copy."""
from collections import Counter, defaultdict
from fractions import Fraction
from math import dist
import re
from xml.etree import ElementTree as ET

from pair_inputs import analyze
import attest as audit
import device_limits as limits
import joint_scan
import remnant
import vacancy
from geo_rebuild import alternatives, anchors, pose, xy, quantity
from reaudit import verify_delta


def _models(doc, packages):
    """Bind symbol pins through the single gate and device, never infer pad order."""
    for lib in doc["sch"].findall(".//schematic/libraries/library"):
        name = lib.get("name")
        for ds in lib.findall("./devicesets/deviceset"):
            kind = ds.get("prefix")
            gates = ds.findall("./gates/gate")
            if kind not in ("R", "C") or len(gates) != 1:
                continue
            gate = gates[0]
            symbols = [s for s in lib.findall("symbols/symbol") if s.get("name") == gate.get("symbol")]
            if len(symbols) != 1 or len(symbols[0].findall("pin")) != 2:
                continue
            pins = {p.get("name"):p for p in symbols[0].findall("pin")}
            for dev in ds.findall("devices/device"):
                label = dev.get("package")
                options = packages.get((name, label), [])
                if len(options) != 1 or len(options[0].findall("pad")) != 2:
                    continue
                pkg = options[0]
                if any(p.tag in ("smd", "via", "hole", "polygon") or p.get("layer") in ("1","16")
                       for p in pkg):
                    continue
                pads = {p.get("name"):p for p in pkg.findall("pad")}
                mapping = dev.findall("connects/connect")
                if (len(mapping) != 2 or any(m.get("gate") != gate.get("name") for m in mapping)
                        or set(pins) != {m.get("pin") for m in mapping}
                        or set(pads) != {m.get("pad") for m in mapping}):
                    continue
                accepted = ({"1","2"}, {"A","B"}, {"P$1","P$2"})
                if set(pins) not in accepted or set(pads) not in accepted:
                    continue
                model = name, ds.get("name"), dev.get("name", "")
                if re.search("POL|TANT|ELECTRO|POT|THERM|TRIM|DIODE|ELCO|BATT",
                             " ".join((*model[1:], label, gate.get("symbol"))), re.I):
                    continue
                links = [(m.get("pin"), m.get("pad"), xy(pins[m.get("pin")]), xy(pads[m.get("pad")]))
                         for m in mapping]
                if (any(not _valid_pad(p) for p in pads.values()) or
                        any(p.get("direction","pas") != "pas" for p in pins.values())):
                    continue
                yield dict(kind=kind, pkg=label, model=model, pads=pads, pins=pins, mapping=links,
                           part=ET.Element("part", library=name, deviceset=model[1], device=model[2]),
                           inst=ET.Element("instance", gate=gate.get("name")),
                           element=ET.Element("element", library=name, package=label))


def _valid_pad(p):
    drill = float(p.get("drill", 0))
    dia = float(p.get("diameter", 0))
    return (0 < drill <= 10 and (not dia or drill < dia <= 20)
            and p.get("shape", "round") in {"round","square","octagon"})


def _ends(doc):
    tips = remnant._terminals(doc)
    pins = set(anchors.pin_positions(anchors.electrical_data(doc)).values())
    extra = defaultdict(list)
    for net in doc["sch"].findall(".//nets/net"):
        for seg in net.findall("segment"):
            degree = Counter(pt for w in seg.findall("wire") for pt in remnant._vertices(w))
            for pt, count in degree.items():
                if count >= 2 and pt not in tips and pt not in pins:
                    extra[pt].append((net.get("name"), seg, "through", pt))
    tips.update({p:v[0] for p,v in extra.items() if len(v)==1})
    return tips


def _copper(doc):
    packages, layers = remnant._routes(doc)
    merged = defaultdict(list)
    for layer, points in layers.items():
        for pos, (net, degree, _) in points.items():
            merged[pos].append((net, degree, layer))
    pads = {p:(v[0][0], sum(k[1] for k in v), p, tuple(sorted(k[2] for k in v)))
            for p, v in merged.items() if len({k[0] for k in v})==1}
    occupied = list(vacancy._obstacles(doc, packages))
    occupied += [(xy(h), max(float(h.get("drill","0"))/2, float(h.get("diameter","0"))/2))
                 for tag in ("via","hole") for h in doc["brd"].findall(".//signals//"+tag)
                 + doc["brd"].findall(".//plain/"+tag)]
    traces = [(s.get("name"), remnant._vertices(w), float(w.get("width",0))/2, w.get("curve"))
              for s in doc["brd"].findall(".//signals/signal") for w in s.findall("wire")
              if w.get("layer") in {str(i) for i in range(1,17)}]

    def free(net, pos, pad):
        radius = float(pad.get("diameter", 0))/2 or float(pad.get("drill"))/2 + .2
        if any(dist(q, pos) <= radius+r for q,r in occupied):
            return False
        for n, (a,b), r, arc in traces:
            if n != net and (float(arc or 0) or vacancy._edge(pos, a, b) <= radius+r):
                return False
        return True
    return packages, pads, free


def _symmetric(model):
    for pair in ("pads","pins"):
        a,b = model[pair].values()
        if any(abs(x+y)>1e-7 for x,y in zip(xy(a),xy(b))):
            return False
        def shape(p):
            return {k:v for k,v in p.attrib.items() if k not in ("name","x","y","rot")}
        if shape(a) != shape(b):
            return False
    return True


def _candidates(doc):
    if len(doc["sch"].findall(".//sheets/sheet")) != 1:
        return []
    tips = _ends(doc)
    if not any(t[2] in ("wire","junction","direct") for t in tips.values()):
        return []
    packages, pads, free = _copper(doc)
    elements = doc["brd"].findall(".//elements/element")
    instances = doc["sch"].findall(".//instances/instance")
    parts = doc["sch"].findall(".//parts/part")
    names = {p.get("name") for p in parts+elements}
    used = {(p.get("library"), p.get("deviceset"), p.get("device","")) for p in parts}
    sites = defaultdict(dict)
    for model in _models(doc, packages):
        links, kind = model["mapping"], model["kind"]
        ref, basis = remnant._reference(kind, names)
        if basis in ("temporary","neighbours") or (basis=="tail" and ref==kind+"2"):
            # An isolated predecessor or multiple numbering gaps cannot identify the old ref.
            ref = ""
        for center, rot, a, b in alternatives(tips, [x[2] for x in links]):
            tags = (a[2], b[2])
            if (a[0] == b[0] or not set(tags).intersection(("wire","junction","direct"))
                    or any(dist(center,xy(i)) < .15 for i in instances)):
                continue
            nets = a[0], b[0]
            for t, tr, c, d in alternatives(pads, [x[3] for x in links]):
                if (c[0], d[0]) != nets or any(dist(t,xy(i)) < .3 for i in elements):
                    continue
                leaves = sum(x[1] == 1 or len(x[3]) > 1 for x in (c,d))
                aligned = any(e.get("package")==model["pkg"] and e.get("library")==model["model"][0]
                              and (xy(e)[0]==t[0] or xy(e)[1]==t[1])
                              and dist(t,xy(e)) <= dist(c[2],d[2]) for e in elements)
                if not leaves and not (aligned and ("junction" in tags or tags==("wire","wire"))):
                    continue
                if "through" in tags and not (leaves or aligned):
                    continue
                if any(not free(x[0], x[2], model["pads"][link[1]])
                       for x,link in zip((c,d), links)):
                    continue
                if _symmetric(model) and rot in ("R180","R270"):
                    continue
                actual = [(k,pad,tip[0],tip[1]) for (k,pad,*_),tip in zip(links,(a,b))]
                key = (kind,tuple(sorted((a[3], b[3]))),tuple(sorted((c[2],d[2]))))
                site = dict(model, ref=ref, basis=basis, nets=nets, center=center, rot=rot, t=t, tr=tr,
                            links=actual, leaves=leaves, tags=sorted(tags), layers=[c[3], d[3]],
                            aligned=aligned, installed=model["model"] in used)
                sites[key][model["model"],center,rot,t,tr] = site
    found = []
    for variants in sites.values():
        options = list(variants.values())
        models = {p["model"] for p in options}
        if len(models)>1:
            matched = {p["model"] for p in options if p["installed"] and p["aligned"]}
            if len(matched)!=1:
                continue
            options = [p for p in options if p["model"] in matched]
        if len(options) > 1:
            # An asymmetric symbol has two possible centres, even when its
            # terminals match. Use only an unambiguous local orientation convention.
            lib, ds, _ = options[0]["model"]
            refs = {p.get("name") for p in parts if p.get("library")==lib and p.get("deviceset")==ds}
            styles = {i.get("rot","R0") for i in instances if i.get("part") in refs}
            options = [p for p in options if p["rot"] in styles]
        if len(options) == 1:
            found.append(dict(options[0], inferredLayout=len(variants)>1))
    # An isolated copper bend can mimic a via bridging two outer layers.
    # Keep a weaker all-bend pair only if there is no competing free end
    # for these same logical terminals. Never choose between tied footprints.
    strong = {(s["kind"],tuple(sorted(s["nets"])),s["center"]) for s in found if s["leaves"]}
    return [s for s in found if s["leaves"] or
            (s["kind"],tuple(sorted(s["nets"])),s["center"]) not in strong]


def _public(slot):
    return dict(ref=slot["ref"], kind=slot["kind"], nets=sorted(slot["nets"]),
                basis=slot["basis"], evidence=slot["tags"]+["two drilled pads","net pair"],
                slot=dict(sch=slot["center"], brd=slot["t"], rot=slot["rot"], tr=slot["tr"]),
                layerEnds=slot["layers"], freeEnds=slot["leaves"], inferredLayout=slot["inferredLayout"])


def scan(data):
    return [_public(s) for s in _candidates(anchors.parse_pair(data))]


def check_pair(before, after, edits, added):
    """Compatibility wrapper for both SMD and PTH insertions. Validate saved XML."""
    plain = joint_scan.check_pair(before, after, edits, added)
    if not added or plain["ok"]:
        return plain
    try:
        doc = audit.parse(after)
        audit.need(re.fullmatch(r"[RC]\d+",added), "invalid ref")
        p,e,inst,logical,contacts,pins,pads = audit.site(doc, added)
        audit.leaf(p, "name library library_urn deviceset device value")
        audit.leaf(e, "name library library_urn package value x y rot")
        audit.leaf(inst, "part gate x y rot")
        for _, seg, edge in logical:
            pin = audit.one(t for t in pins if t.get("name")==edge.get("pin"))
            audit.leaf(edge,"part gate pin")
            if seg.findall("wire"):
                audit.on_end(inst,pin,seg)
            else:
                joint_scan.direct_contact(doc,seg,added,inst,pin)
            seg.remove(edge)
        for net,edge in contacts:
            pad = audit.one(t for t in pads if t.get("name")==edge.get("pad"))
            audit.leaf(edge,"element pad")
            audit.need(pad.tag=="pad" and _valid_pad(pad),"unsupported PTH")
            end = joint_scan.pin_center(e,pad)
            audit.need(any(dist(end,pt)<=.0002 for wire in net.findall("wire")
                           if wire.get("layer") in ("1","16") for pt in remnant._vertices(wire)),
                       "no physical route end")
            net.remove(edge)
        doc["sch"].find("drawing/schematic/parts").remove(p)
        audit.one(doc["sch"].findall("drawing/schematic/sheets/sheet/instances")).remove(inst)
        doc["brd"].find("drawing/board/elements").remove(e)
        cand = audit.one(_candidates(doc))
        audit.need(cand["model"]==(p.get("library"),p.get("deviceset"),p.get("device",""))
                   and cand["kind"]==added[0] and cand["pkg"]==e.get("package")
                   and dist(cand["t"], xy(e))<=.0002 and dist(cand["center"], xy(inst))<=.0002
                   and cand["rot"]==inst.get("rot","R0") and cand["tr"]==e.get("rot","R0"),
                   "candidate mismatch")
        stripped = {k:ET.tostring(v,encoding="utf-8") for k,v in doc.items()}
        return audit.check_pair(before,stripped,edits,None)
    except (ValueError, LookupError, ArithmeticError, AttributeError, TypeError, StopIteration):
        return dict(ok=False,reason="through-hole evidence or inverse mismatch")


def _extra(facts, parts, slot):
    nets = set(slot["nets"])
    for ds, mark, pins in facts["devices"]:
        ports = {k.upper():n for k,n in pins}
        vcc = ports.get("VCC",ports.get("VCC+"))
        gnd = ports.get("GND")
        if not vcc or not gnd or not vacancy.ground(gnd):
            continue
        if limits._models(ds,mark,"NE555[A-Z]*"):
            if slot["kind"]=="C" and gnd in nets:
                if nets=={gnd,vcc}:
                    yield dict(mode="timer_bypass",recommendation=100000)
                elif nets=={gnd,ports.get("CON",ports.get("CONT"))}:
                    yield dict(mode="timer_control",recommendation=10000)
                elif (ports.get("TRI", ports.get("TRIG"))==ports.get("TRE", ports.get("THRES"))
                      and nets=={gnd,ports.get("TRI",ports.get("TRIG"))}):
                    yield dict(mode="timer_period",requiresFrequency=True)
            dis = ports.get("DIS",ports.get("DISCH"))
            if slot["kind"]=="R" and nets=={vcc,dis}:
                # Distinguish a MOSFET gate pull-up from the timing path.
                if any(limits._pin(t,"G")==dis and limits._pin(t,"S")==gnd
                       for _,_,t in facts["devices"]):
                    yield dict(mode="timer_gate_pullup",requiresDriveBudget=True)
        if slot["kind"]!="R" or not re.match(r"(?:AT)?24",ds.upper()) or vcc not in nets:
            continue
        if not all(k in ports for k in ("SDA","SCL","A0","A1","A2")):
            continue
        bank = {ports[k] for k in ("A0","A1","A2")}
        if len(bank)!=3 or vcc in bank or gnd in bank or not bank.intersection(nets):
            continue
        peers = [p for p in parts.values() if p["kind"]=="R" and vcc in limits.wires(p)
                 and limits.wires(p).intersection(bank)]
        if (len(peers)==2 and {next(iter(limits.wires(p)-{vcc})) for p in peers}
                == bank-nets and all(p["pkg"]==slot["pkg"] for p in peers)):
            vals = {limits.value(p) for p in peers}
            if len(vals)==1 and None not in vals and 0<min(vals)<=10000:
                yield dict(mode="address_pullup",hypothesis=min(vals),peerCount=2,
                           assumption="matching address straps")


def _selection(facts, parts, slot, ref, values):
    kind = slot["kind"]
    rows = limits.rules(facts,parts,ref,kind,slot["nets"]) + list(_extra(facts,parts,slot))
    if len(rows)>1:
        return None
    row = rows[0] if rows else {"mode":"unresolved"}
    if values is not None:
        keys = [k for k in (slot["ref"],kind) if k and k in values]
        if len(keys)!=1:
            return None
        supplied = values[keys[0]]
        if not isinstance(supplied,dict):
            supplied = {"q":supplied}
        raw = supplied.get("q")
        if isinstance(raw,bool) or not isinstance(raw,(float,int,Fraction)) or not 0<raw<=10**12:
            return None
        if row.get("supported") and raw!=row["nominal"]:
            return None
        return dict(mode=row["mode"],q=raw,basis="external",supported=supplied.get("supported") is True)
    for key in ("nominal","recommendation","hypothesis"):
        if row.get(key):
            return dict(mode=row["mode"],q=row[key],basis=key,
                        supported=bool(row.get("supported") and key=="nominal"))


def _reject(reason):
    return None,dict(ref="",supported=False,reason=reason)


def propose(data, values=None):
    facts,parts,doc=analyze(data)
    options = _candidates(doc)
    if len(options)!=1:
        return _reject("no unique drilled footprint")
    slot = options[0]
    if limits.disputed(doc).intersection(slot["nets"]) or any(
            not limits.joined(p) or p["sch"]!=p["pcb"] for p in parts.values()):
        return _reject("other unresolved edits")
    used = {n.get("name") for ext,tag in (("sch","part"),("brd","element")) for n in doc[ext].iter(tag)}
    ref = next((slot["kind"]+str(i) for i in range(90001,100000) if slot["kind"]+str(i) not in used),None)
    if not ref:
        return _reject("no free temporary name")
    choice = _selection(facts,parts,slot,ref,values)
    if not choice:
        return _reject("requires independent component value")
    q = Fraction(str(choice["q"]))
    mark = joint_scan.marked(q,slot["kind"])
    if quantity(mark,slot["kind"])!=q:
        return _reject("unsupported precision")
    after = joint_scan.gate.assemble(doc,{},dict(slot,ref=ref,value=mark))
    if not check_pair(data,after,{},ref)["ok"] or verify_delta(data,after,["lost:"+ref]):
        return _reject("reverse check")
    if scan(after) or any(r["violation"] or (r["ref"]==ref and r.get("conditional"))
                          for r in limits.scan(after)):
        return _reject("residual or operating condition")
    choice["q"] = float(q)
    choice["supported"] &= not slot["inferredLayout"] and slot["leaves"]>=1
    return after,dict(choice,ref=ref,guess=slot["ref"],inverse=True,drilled=True,
                      inferredLayout=slot["inferredLayout"],preview=True)

