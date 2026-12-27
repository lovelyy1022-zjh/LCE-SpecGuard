"""Local, target-masked review of one-sided assembly codes. R in ohms, C in pF.

The installed value is read only for the *last* equality comparison. In particular
the technology's VALUE, VALUE_PART, description and distributor SKU never vote.
"""
from collections import defaultdict
import re
from unicodedata import normalize

import single_inputs  # Set up frozen import paths before loading the previous verifier.
import nominal_proof as base
import device_limits as dl
from rated_guard import rated


_CODE = {"MPN","MFG#","MFGPN","MFRPN","MFPN","MFGRPARTNUMBER","MANUFACTURERPARTNUMBER",
         "MFRPARTNUMBER","MANUFACTURERPART#","MFRPART#","MANUFACTURERPARTNO","MFRPARTNO",
         "MANUFACTURERPN","MFGPARTNUMBER","MFGPARTNO","MFGPARTNUM","MFRPARTNUM","制造商料号"}
_MAKER = {"MF","MFR","MFG","MFGR","MANUFACTURER","MANUFACTURERNAME","制造商"}
_NAMES = {
    "YAGEO":("YAGEO","YAGEO CORPORATION","YAGEO CORP","YAGEO PHYCOMP","国巨"),
    "MURATA":("MURATA","MURATA ELECTRONICS","MURATA ELECTRONICS NORTH AMERICA",
              "MURATA MANUFACTURING","MURATA MANUFACTURING CO LTD","村田"),
    "VISHAY":("VISHAY","VISHAY VITRAMON","VISHAY DRALORIC","VISHAY INTERTECHNOLOGY"),
    "PANASONIC":("PANASONIC","PANASONIC ELECTRONIC COMPONENTS","PANASONIC INDUSTRY",
                 "PANASONIC CORPORATION","松下"),
    "SAMSUNG":("SAMSUNG","SAMSUNG ELECTRO-MECHANICS","SAMSUNG ELECTRO-MECHANICS CO LTD","三星"),
    "TDK":("TDK","TDK CORPORATION","TDK CORP"),
    "KEMET":("KEMET","KEMET ELECTRONICS","KEMET CORPORATION"),
    "TE CONNECTIVITY":("TE CONNECTIVITY","TE CONNECTIVITY PASSIVE PRODUCT","NEOHM"),
}
_BODY = {"0201":("0603",.6,.3),"0402":("1005",1.,.5),"0603":("1608",1.6,.8),
         "0805":("2012",2.,1.25),"1206":("3216",3.2,1.6),"1210":("3225",3.2,2.5)}


def _key(text):
    return re.sub(r"[\s_.,/()\-]+","",normalize("NFKC",text).upper())


_ALIAS = {_key(name):brand for brand,names in _NAMES.items() for name in names}


def _maker(name):
    return _ALIAS.get(_key(name), _key(name))


def _code(text):
    code = re.sub(r"^ERJ-","ERJ",normalize("NFKC",text).upper().strip())
    return re.sub(r"^(RC\d{4}[JF]R)-?07",r"\1-07",code)


def _decode(kind, company, text):
    code = _code(text)
    brand = _maker(company)
    if brand=="PANASONIC" and kind=="R":
        entry = re.fullmatch(r"ERJ([368])GEYJ([1-9]\d)([0-6])V",code)
        if entry:
            case = {"3":"0603","6":"0805","8":"1206"}[entry[1]]
            return "Panasonic ERJ GE", case, float(int(entry[2])*10**int(entry[3]))
    if brand=="VISHAY" and kind=="R" and code.endswith("HP"):
        matched = base._decode(kind,brand,code[:-2])
        if matched:
            return "Vishay CRCW HP", *matched[1:]
    if brand=="MURATA" and kind=="C" and code.startswith("GCM"):
        matched = base._decode(kind,brand,"GRM"+code[3:])
        if matched:
            return "Murata GCM", *matched[1:]
    if brand=="MURATA" and kind=="C" and code.startswith("GRM") and code.endswith("K"):
        return base._decode(kind,brand,code[:-1])
    if brand=="KEMET" and kind=="C":
        entry = re.fullmatch(r"C(0402|0603|0805|1206)C([1-9]\d)([0-7])[JKM][0-9]R[AE]C(?:TU|AUTO)",code)
        if entry:
            return "Kemet X7R", entry[1], float(int(entry[2])*10**int(entry[3]))
    if brand=="TDK" and kind=="C":
        entry = re.fullmatch(r"CGA5L1X7S1A([1-9]\d)([0-7])[KM]160AC",code)
        if entry:
            return "TDK CGA", "1206", float(int(entry[1])*10**int(entry[2]))
    return base._decode(kind,brand,code)


def _case(kind, name):
    """No bare substring search: disambiguate a metric 0603 from an imperial 0603."""
    simple = re.sub(r"[\s_.()/-]+","_",name.upper()).strip("_")
    simple = re.sub(r"_PAD\d+_\d+X\d+_\d+MM_(?:HAND)?SOLDER$","",simple)
    simple = re.sub(r"_(M|METRIC)$",r"\1",simple)
    ipc = re.fullmatch(("RESC" if kind=="R" else "CAPC")+r"(\d{4})X\d{2,3}[NML]",simple)
    if ipc:
        return next((k for k,v in _BODY.items() if v[0]==ipc[1]),None)
    part = r"(?:R|RES|RESISTOR)" if kind=="R" else r"(?:C|CAP|CAPACITOR)"
    token = re.fullmatch(r"(?:SMD_?)?(?:"+part+r"_?)?(\d{4})(?:_(\d{4}))?"
                         r"(M|METRIC)?(?:_?(?:"+part+r"|SMD|REFLOW))?",simple)
    if not token:
        return None
    number, second, metric = token.groups()
    if second:
        return number if number in _BODY and _BODY[number][0]==second else None
    if metric or number not in _BODY:
        return next((k for k,v in _BODY.items() if v[0]==number),None)
    return number if number in _BODY else None


def _lands(index, doc, element, case):
    """Coarse footprint sanity check. No implicit dimensional unit conversion."""
    library = index[doc["brd"],".//libraries/library"][element.get("library")]
    package = index[library,"packages/package"][element.get("package")]
    pads = package.findall("smd")
    if len(pads)!=2 or len({pad.get("layer") for pad in pads})!=1:
        return False
    if pads[0].get("layer") not in {"1","16"}:
        return False
    dx,dy = [abs(float(pads[0].get(a))-float(pads[1].get(a))) for a in ("x","y")]
    _,length,width = _BODY[case]
    span = max(dx,dy)
    if not (.70*length<=span<=1.36*length and min(dx,dy)<=.02):
        return False
    extent = 0.
    for pad in pads:
        angle = pad.get("rot","R0")
        if angle not in ("R0","R90","R180","R270"):
            return False
        along,across = float(pad.get("dx")),float(pad.get("dy"))
        if (dy>dx) != (angle in ("R90","R270")):
            along,across = across,along
        if not (.22*length<=along<=length and .45*width<=across<=2.2*width):
            return False
        extent += along/2
    return extent < span


def _selected(part, kind, case):
    """Only instance selection identifiers, never displayed VALUE or default attributes."""
    choices = []
    tech = part.get("technology","")
    if tech and not re.fullmatch(r"[\d.]+%",tech) and tech not in _BODY:
        choices.append(tech)
    device = part.get("device","")
    if device.startswith(case+"_"):
        choices.append(device[len(case)+1:])
    group = part.get("deviceset","")
    if group.endswith("-*-?"):
        choices.append(group[:-4])
    match = re.fullmatch(r"SMD-(?:RES|CAP)-([^-]+)-.+\("+case+r"\)",group)
    if match:
        choices.append(match[1])
    result = set()
    for text in choices:
        q = rated(text,kind)
        if q and q[0]>0 and q[1] is None:
            result.add(float(q[0]))
    return result


def _bind(ctx, ref):
    _, parts, doc, _, index, _ = ctx
    p = parts[ref]
    nodes = base._identity(doc,ref,p,index)
    codes = [{_code(x) for x in base._attribute(n,_CODE)} for n in nodes]
    brands = [{_maker(x) for x in base._attribute(n,_MAKER)} for n in nodes]
    if not any(codes[:2]):
        return {}
    # The selected library entry can disprove a binding. A library manufacturer's
    # name without any part code is just a generic default.
    actual = set.union(*codes[:2])
    makers = set.union(*brands[:2])
    if (len(actual)!=1 or len(makers)>1 or len(set.union(*codes))>1 or
            len(nodes)>2 and codes[2] and len(makers|brands[2])>1):
        return {"stop":"conflicting part identities"}
    if not makers or not any(c and m for c,m in zip(codes[:2],brands[:2])):
        return {}
    code, = actual
    maker, = makers
    parsed = _decode(p["kind"],maker,code)
    if not parsed:
        return {}
    series, case, q = parsed
    shape = _case(p["kind"], p["pkg"])
    if shape is None:
        return {"unsupported":True}
    if shape != case or not _lands(index,doc,nodes[1],case):
        return {"stop":"ordering code and package disagree"}
    explicit = _selected(nodes[0],p["kind"],case)
    if explicit-{q}:
        return {"stop":"selection conflicts with part identity"}
    return dict(series=series, case=case, q=q, selected=bool(explicit), code=code,
                single=not (all(codes[:2]) and all(brands[:2])))


def _devices(ctx):
    """Resolve supported wildcard controllers against a physically linked instance.

    Do not guess a device from a wildcard family. Keep each pin list associated
    with its schematic instance even when a board contains multiple controllers.
    """
    facts,_,doc,_,index,_ = ctx
    targets = {"TPS56*209":r"(TPS56[23]209)DDC[TR]", "TPS7A05*":r"(TPS7A05)\d{2}P?DBV[TR]"}
    names = index[doc["sch"],".//parts/part"]
    elements = index[doc["brd"],".//elements/element"]
    candidates = {r:node for r,node in names.items()
                  if node is not None and node.get("deviceset") in targets}
    if not candidates:
        return facts["devices"]
    terms = defaultdict(set)
    for net in doc["sch"].iter("net"):
        for pin in net.iter("pinref"):
            r = pin.get("part")
            if r in candidates:
                terms[r].add((pin.get("pin"),net.get("name")))
    result = []
    for name,mark,pins in facts["devices"]:
        if name in targets:
            refs = [r for r,n in candidates.items() if n.get("deviceset")==name and
                    terms[r]=={tuple(p) for p in pins}]
            if len(refs)==1:
                r = refs[0]
                node = elements.get(r)
                if node is not None and node.get("library")==names[r].get("library"):
                    pcb = base._attribute(node,_CODE)
                    sch = base._attribute(names[r],_CODE)
                    if len(pcb)==1 and not (sch-pcb):
                        match = re.fullmatch(targets[name],next(iter(pcb)))
                        if match and (not mark or mark==match[1]):
                            name = match[1]
        result.append((name,mark,pins))
    return result


def _matching(parts, ref, nets, kind, q):
    peers = [p for r,p in parts.items() if r!=ref and p["kind"]==kind and dl.wires(p)==nets]
    return len(peers)==1 and dl.value(peers[0])==q


def _model(chip, pattern):
    return bool(re.fullmatch(pattern,chip[0].upper()) and
                (not chip[1] or re.fullmatch(pattern,chip[1].strip().upper())))


def _translator(devices, parts, ref, nets, q, bad):
    for chip in devices:
        if not _model(chip,r"TXS0102(?:DQM|DCT|DCU|YZP)?"):
            continue
        pins = chip[2]
        va,vb,gnd = dl._pin(pins,"VA","VCCA"),dl._pin(pins,"VB","VCCB"),dl._pin(pins,"GND")
        if not (va and vb and gnd and dl.ground(gnd)) or len({va,vb,gnd})!=3:
            continue
        for side in ("A","B"):
            supply = dl._pin(pins,"V"+side,"VCC"+side)
            first, second = dl._pin(pins,side+"1"),dl._pin(pins,side+"2")
            if not supply or not first or not second or len({supply,first,second})!=3:
                continue
            if bad & {supply,first,second} or supply not in nets or len(nets & {first,second})!=1:
                continue
            if not _matching(parts,ref,{supply,first,second} - (nets-{supply}),"R",q):
                continue
            if any(r!=ref and p["kind"]=="R" and dl.wires(p)==nets for r,p in parts.items()):
                continue
            return dict(role="matched translator pull-ups",effectiveOhm=round(1/(1/q+1/10000),6))
    return {}


# TPS56x209 application table 2. Rbottom is 10 kOhm and output bank 20..68 uF.
_FEEDBACK = {3090:1,3740:1.05,5760:1.2,9530:1.5,13700:1.8,22600:2.5,33200:3.3,54900:5,75000:6.5}


def _buck_filter(devices, parts, switch, source, gnd, high, low):
    if low!=10000 or high not in _FEEDBACK:
        return {}
    voltage = _FEEDBACK[high]
    coils = [d[1] for d in devices if ("INDUCTOR" in d[0].upper() or d[0]=="L")
             and {n for _,n in d[2]}=={source,switch}]
    coil = re.fullmatch(r"(\d+(?:\.\d+)?)[uµμ]H",coils[0],re.I) if len(coils)==1 else None
    minimum = 1.5 if voltage<=1.8 else (2.2 if voltage<=3.3 else 3.3)
    if not coil or not minimum<=float(coil[1])<=4.7:
        return {}
    bank = [dl.value(t) for t in parts.values() if t["kind"]=="C" and dl.wires(t)=={source,gnd}]
    if not bank or not all(bank) or not 20e6<=sum(bank)<=68e6:
        return {}
    return dict(role="feedback and LC reference",nominalOutputV=voltage,
                coilUH=float(coil[1]),bankPF=sum(bank))


def _divider(devices, parts, ref, nets, q, bindings, bad):
    """Cross-check a reciprocal divider with one other independently marked resistor."""
    for chip in devices:
        if _model(chip,r"TPS56[23]209"):
            pin, voltage = "VFB", .765
        elif _model(chip,r"MIC842"):
            pin, voltage = "INP", 1.24
        else:
            continue
        tap, gnd = dl._pin(chip[2],pin), dl._pin(chip[2],"GND")
        if not tap or not gnd or tap not in nets or not dl.ground(gnd):
            continue
        if sum(n==tap for d in devices for _,n in d[2])!=1:
            continue
        neighbors = [(r,t) for r,t in parts.items() if r!=ref and tap in dl.wires(t)]
        if len(neighbors)!=1:
            continue
        r,peer = neighbors[0]
        other = dl.value(peer)
        if not other or peer["kind"]!="R" or bindings.get(r,{}).get("q")!=other:
            continue
        both = nets | dl.wires(peer)
        if len(both)!=3 or gnd not in both or bad & both:
            continue
        source, = both-{tap,gnd}
        top,low = (other,q) if gnd in nets else (q,other)
        expected = voltage*(1+top/low)
        if pin=="VFB":
            switch = dl._pin(chip[2],"SW")
            if not switch or switch in both or switch in bad or not .76<=expected<=7:
                continue
            verified = _buck_filter(devices,parts,switch,source,gnd,top,low)
            if not verified:
                continue
            return dict(verified,outputV=round(expected,6))
        # This check is conditional on an identified load on the sensed source.
        if 1<=expected<=5.5 and any(_model(d,"TPS22917") and dl._pin(d[2],"VIN")==source
                                   and dl._pin(d[2],"GND")==gnd for d in devices):
            return dict(role="supervised divider and load",tripV=round(expected,6))
    return {}


def _cap(devices, parts, ref, nets, q, bad):
    for chip in devices:
        pins = chip[2]
        if (_model(chip,r"TPS56[23]209") and q==100000
                and {dl._pin(pins,"VBST"),dl._pin(pins,"SW")}==nets
                and not any(dl._pin(pins,"VBST") in dl.wires(p) for r,p in parts.items() if r!=ref)):
            return dict(role="specified bootstrap capacitor",nominalPF=q)
        gnd = dl._pin(pins,"GND","VSS")
        if not gnd or not dl.ground(gnd) or gnd not in nets:
            continue
        rail, = nets-{gnd}
        bank = [t for r,t in parts.items() if r!=ref and t["kind"]=="C" and dl.wires(t)==nets]
        if _model(chip,"TPS63900") and dl._pin(pins,"VOUT")==rail and not bank:
            lx = {dl._pin(pins,"LX1"),dl._pin(pins,"LX2")}
            if len(lx)==2 and None not in lx and not lx & (nets|bad) and q==22000000 and any(
                    {n for _,n in d[2]}==lx and re.fullmatch(r"2\.2[uµμ]H",d[1],re.I) for d in devices):
                return dict(role="specified converter output",nominalPF=q)
        if _model(chip,r"TPS7A05(?:\d{2})?") and q==1000000:
            pair = {dl._pin(pins,"VIN","IN"),dl._pin(pins,"VOUT","OUT")}
            if rail in pair and None not in pair and len(pair)==2 and not pair & (bad|{gnd}):
                peers = [p for r,p in parts.items() if r!=ref and p["kind"]=="C"
                         and p["pkg"]==parts[ref]["pkg"] and dl.wires(p)==(pair-{rail})|{gnd}]
                if len(peers)==1 and dl.value(peers[0])==q:
                    return dict(role="regulator input and output pair",nominalPF=q)
        if not any(n==rail and pin.upper() in {"VDD","VCC","VIN","VOUT","AVDD","DVDD"}
                   for pin,n in pins):
            continue
        matched = [t for t in bank if t["pkg"]==parts[ref]["pkg"]]
        if matched and all(dl.value(t)==q for t in matched) and all(dl.value(t) for t in bank):
            return dict(role="verified supply and matching bank",totalPF=q+sum(dl.value(t) for t in bank))
    return {}


def _operating(ctx, ref, q, bindings, devices):
    facts, originals, _, bad, _, _ = ctx
    target = dict(originals[ref],sch="",pcb="",library="")
    parts = {**originals,ref:target}
    nets = dl.wires(target)
    if nets & bad or not dl.joined(target):
        return {}, False
    data = {"devices":facts["devices"]}
    kind = target["kind"]
    rules = dl.rules(data,parts,ref,kind,sorted(nets),q)
    if (not base.fits(q,base.profile(data,parts,ref,target)) or
            any(row.get("conditional") or row["violation"] for row in rules)):
        return {}, True
    for row in rules:
        if row["mode"] in {"usb_ldo","vusb","type_c_rd"} and row.get("recommendation")==q:
            return dict(role="matching pin recommendation",nominal=q),False
        if row["mode"] in {"xtal_load","i2c_pullup"} and row.get("hypothesis")==q:
            return dict(role="matched functional pair"),False
    if kind=="C":
        return _cap(devices,parts,ref,nets,q,bad),False
    return (_translator(devices,parts,ref,nets,q,bad) or
            _divider(devices,parts,ref,nets,q,bindings,bad)),False


def _decline(prior, reason, block=False):
    return dict(prior, unique=False, q=None, conflict=False, single=False, reason=reason,
                block=block, evidence=[], alternatives=[], specified=False)


def _review(ctx, ref, prior, bindings, owners, devices):
    p = ctx[1][ref]
    baseline = dict(prior, single=False, block=False)
    if prior.get("inserted") or not dl.joined(p):
        return baseline
    b = bindings.get(ref,{})
    if "stop" in b:
        return _decline(prior,b["stop"],True)
    if "unsupported" in b:
        return _decline(prior,"unverified physical identity")
    if not b:
        if prior.get("unique") and "RP2040 USB termination" not in prior["evidence"]:
            return _decline(prior,"no independent identity")
        return baseline
    q = b["q"]
    if (prior["unique"] and prior["q"]!=q) or prior["reason"]=="incompatible specifications":
        return _decline(prior,"incompatible specifications",True)
    rule, veto = _operating(ctx,ref,q,bindings,devices)
    if veto:
        return _decline(prior,"operating evidence disagrees",True)
    if set(dl.wires(p)) & ctx[3]:
        return _decline(prior,"branch connectivity disputed")
    # Repeated order codes are not repeated independent measurements.
    others = owners[b["code"]]-{ref}
    if any(bindings.get(r,{}).get("q")!=q or dl.value(ctx[1][r])!=q for r in others):
        return _decline(prior,"unconfirmed repeated identity")
    independent = prior["unique"] and "RP2040 USB termination" in prior["evidence"]
    if b["single"] and not (independent or (rule and b["selected"])):
        return _decline(prior,"no independent operating corroboration")
    observed = dl.value(p)
    conflict = observed is not None and observed!=q
    side = "single instance" if b["single"] else "paired instances"
    tags = [side,b["series"],"bound package and pads"]
    if b["selected"]:
        tags.append("matching instance selection")
    if rule:
        tags.append(rule["role"])
    if independent:
        tags.append("RP2040 USB termination")
    domain = [dict(a, exact=False, excluded=["distinct specification"])
              for a in prior["alternatives"] if a["q"]!=q]
    domain.append(dict(q=q, basis=tags, exact=True, excluded=[]))
    return dict(baseline, unique=True, q=q, single=b["single"], comparable=observed is not None,
                conflict=bool(conflict), specified=True, evidence=tags, operating=rule,
                reason="nominal mismatch" if conflict else "nominal determined",
                alternatives=domain)


def infer_all(state, wide=None, trials=()):
    """Read only current documents and frozen hypotheses. No original or truth data."""
    ctx = base._parse(state["sch"],state["brd"])
    frozen = tuple(trials or ())
    previous = {r:base._proof(ctx,r,wide,frozen) for r in sorted(ctx[1])}
    devices = _devices(ctx)
    bindings = {}
    owners = defaultdict(set)
    excluded = {t.get("ref") for t in frozen if t.get("missing")}
    for side, tag in (("sch",".//parts/part"),("brd",".//elements/element")):
        for ref,node in ctx[4][ctx[2][side],tag].items():
            if node is None or ref in excluded or re.fullmatch(r"[RC]9\d{4}",ref):
                continue
            for code in base._attribute(node,_CODE):
                owners[_code(code)].add(ref)
    errors = (LookupError,ValueError,ArithmeticError,TypeError,AttributeError,StopIteration)
    for ref, row in previous.items():
        if ref in excluded or re.fullmatch(r"[RC]9\d{4}",ref) or not dl.joined(ctx[1][ref]):
            continue
        try:
            metadata = _bind(ctx,ref)
        except errors:
            metadata = {"unsupported":True}
        bindings[ref] = metadata
    result = {}
    for ref, prior in previous.items():
        try:
            result[ref] = _review(ctx,ref,prior,bindings,owners,devices)
        except errors:
            result[ref] = _decline(prior,"unresolved evidence")
    return result


def infer(state, ref, wide=None, trials=()):
    return infer_all(state,wide,trials).get(ref,_decline({},"unknown device"))
