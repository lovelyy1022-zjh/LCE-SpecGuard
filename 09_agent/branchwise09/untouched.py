"""Read-only residual review of unchanged branches in two EAGLE byte pairs.

No BOM, source path, repair actions, answer key or board reference is accepted.
A block means engineering review before release. It never licenses a value edit.
"""
from collections import Counter, defaultdict
from math import dist, isfinite, log
import re

from branch_inputs import analyze
import device_limits as dl
import loose
import remnant
import thru
import vacancy
from field_facts import library_value
from geo_rebuild import point, quantity, templates, xy


def _alert(site, reason, block, **details):
    return dict(site=site,reason=reason,block=bool(block),evidence=details)


def _extreme(w,q):
    """A masked prediction is only a second witness for a circuit-derived test."""
    if not isinstance(w,dict) or not all(w.get(k) is True for k in ("valid","outside","extreme")):
        return None
    bounds=w.get("interval")
    est=w.get("estimate")
    if not isinstance(bounds,(list,tuple)) or len(bounds)!=2 or w.get("fixedMatch"):
        return None
    lo,hi=bounds
    if not all(type(x) in (int,float) and isfinite(x) and x>0 for x in (lo,hi,est)):
        return None
    if not lo<=est<=hi or lo<=q<=hi:
        return None
    return dict(estimate=est,low=lo,high=hi,suspect=w.get("suspect") is True)


def _pin_map(pins):
    ports={}
    for pin,net in pins:
        p=pin.upper()
        if p in ports and ports[p]!=net:
            return {}
        ports[p]=net
    return ports


def _led_branch(devices, wires, usage):
    """Isolated single LED anode, grounded cathode, AVR push-pull source."""
    for ds,mark,pins in devices:
        if not re.search(r"(^|[-_])LED($|[-_])", ds.upper()):
            continue
        led=_pin_map(pins)
        node=led.get("A",led.get("+"))
        ground=led.get("C",led.get("K",led.get("-","")))
        if (node not in wires or not vacancy.ground(ground) or usage[node]!=1
                or sum(n==node for _,_,t in devices for _,n in t)!=1):
            continue
        source,=wires-{node}
        for name,value,ports in devices:
            if not dl._models(name,value,r"ATTINY[-_]?(25|45|85)(?:[-_][A-Z0-9]+)?"):
                continue
            chip=_pin_map(ports)
            if chip.get("GND")!=ground or dl.power(chip.get("VCC",""))!=5:
                continue
            if any(n==source and re.match(r"^PB[0-4](?:/|$)",pin)
                   and "RESET" not in pin for pin,n in chip.items()):
                return True
    return False


def _timer_branch(devices, parts, wires, usage):
    """Require a separate timing network, trigger collector and grounded emitter."""
    for ds,mark,pins in devices:
        if not dl._models(ds,mark,r"(?:\*|NE|SA|NA|LM)?555[A-Z]*"):
            continue
        chip=_pin_map(pins)
        trigger=chip.get("TR",chip.get("TRIG"))
        thresh=chip.get("THR",chip.get("THRES"))
        rail=chip.get("V+",chip.get("VCC"))
        ground=chip.get("GND","")
        if (not trigger or not rail or not thresh or not vacancy.ground(ground)
                or len({ground,rail,trigger,thresh})!=4 or {trigger,rail}!=wires
                or chip.get("DIS",chip.get("DISCH"))!=thresh or usage[trigger]!=1):
            continue
        if not all(any(p["kind"]==kind and dl.wires(p)=={thresh,other} and dl.value(p)
                       for p in parts.values()) for kind,other in (("R",rail),("C",ground))):
            continue
        for name,value,bank in devices:
            t=_pin_map(bank)
            if (t.get("C")==trigger and t.get("E")==ground and t.get("B")
                    and t["B"] not in (trigger,ground,rail) and
                    any(p["kind"]=="R" and t["B"] in dl.wires(p) and dl.value(p)
                        for p in parts.values())):
                return True
    return False


def _channel_groups(devices,parts):
    """Distinct address straps or parallel LED outputs on the same controller."""
    bynet=defaultdict(list)
    for ref,p in parts.items():
        if p["kind"]=="R":
            for net in dl.wires(p):
                bynet[net].append(ref)
    led={}
    for name,value,pins in devices:
        m=_pin_map(pins)
        if name.upper().startswith("LED") and "A" in m and "C" in m:
            led[m["A"]]=(name,value,m["C"])
    for _,_,pins in devices:
        m=_pin_map(pins)
        groups=defaultdict(set)
        for pin,net in m.items():
            if len(bynet[net])!=1:
                continue
            ref=bynet[net][0]
            p=parts[ref]
            if len(dl.wires(p))!=2:
                continue
            other,=dl.wires(p)-{net}
            if (re.fullmatch("A[012]",pin) and "SDA" in m and "SCL" in m
                    and other==m.get("VCC",m.get("VDD"))):
                groups[("address",p["pkg"],other)].add(ref)
            if (other in led and vacancy.ground(led[other][2]) and len(bynet[other])==1
                    and re.fullmatch(r"(?:GPIO|P[A-Z]|OUT)\d+(?:/.*)?",pin)):
                groups[("indicator",p["pkg"],led[other])].add(ref)
        for (name,_,_),refs in groups.items():
            if len(refs)>=3:
                yield name,refs


def _values(facts,parts,untouched,wide):
    devices=facts["devices"]
    usage=Counter(n for p in parts.values() for n in dl.wires(p))
    preserved={r:dl.value(parts[r]) for r in untouched if parts[r]["kind"]=="R"}
    channels=list(_channel_groups(devices,parts))
    for ref,q in sorted(preserved.items()):
        if not q:
            continue
        p=parts[ref]
        site="common:"+ref
        fixed=quantity(library_value(p),"R")
        if fixed and float(fixed)!=q:
            yield _alert(site,"explicit device nominal conflict",True,ohms=q,nominal=float(fixed))
            continue
        w=wide.get(ref,{})
        prior=_extreme(w,q)
        if prior is None:
            continue
        nets=dl.wires(p)
        if (q<prior["low"] and w.get("role")=="led" and _led_branch(devices,nets,usage)):
            # ATtiny25/45/85 table 21-1. Compare load at the guaranteed
            # source test point only. No extrapolated pin or LED I-V curve.
            vf=round(4.3-.010*q,5)
            if vf>0:
                yield _alert(site,"indicator drive above verified test envelope",
                             vf>=3.2 and prior["low"]>=2*q and prior["estimate"]>=5*q,
                             ohms=q,driveMA=10,vohMinV=4.3,assumedMaxVf=3.2,
                             breakEvenVf=vf,intervalLow=prior["low"])
            continue
        if (q>prior["high"] and _timer_branch(devices,parts,nets,usage)):
            # Deliberate stress case, not the IC's propagation-time specification.
            rise=q*100e-6*log(1.5)
            if rise>=10:
                yield _alert(site,"collector trigger release requires timing review",
                             prior["suspect"] and q>=10*prior["estimate"] and q>=3*prior["high"],
                             ohms=q,assumedLoadPF=100,screenUs=10,riseToThirdUs=round(rise,4),
                             intervalHigh=prior["high"],estimate=prior["estimate"])
            continue
        for name,group in channels:
            if ref not in group:
                continue
            peer={preserved.get(k) for k in group-{ref}}
            if len(peer)!=1 or not next(iter(peer)):
                continue
            v,=peer
            if prior["low"]<=v<=prior["high"] and max(v,q)>=10*min(q,v):
                yield _alert(site,"independent channel values disagree",prior["suspect"],
                             role=name,peers=len(group)-1,ohms=q,peerOhms=v)
                break


def _axis(a,b):
    if a==b or (a[0]!=b[0] and a[1]!=b[1]):
        return None
    return round(abs(a[0]-b[0])+abs(a[1]-b[1]),4)


def _neighbors(p,pitch):
    x,y=p
    for dx,dy in ((pitch,0),(-pitch,0),(0,pitch),(0,-pitch)):
        yield point(x+dx,y+dy)


def _gaps(doc,bad):
    """One open drawing wire may terminate opposite an already populated node.

    Corroborate with an exposed copper leaf and a second exact SMD landing,
    even when the latter is part of a routed bend. No net labels leave this function.
    """
    packages,layers=remnant._routes(doc)
    if not any(v[1]==1 for table in layers.values() for v in table.values()):
        return
    shapes=set()
    for kind,_,_,_,links in templates(doc,packages):
        drawing=_axis(links[0][2],links[1][2])
        copper=_axis(links[0][3],links[1][3])
        if drawing and copper:
            shapes.add((kind,drawing,copper))
    names={p.get("name") for ext,tag in (("sch","part"),("brd","element")) for p in doc[ext].iter(tag)}
    occupied=list(vacancy._obstacles(doc,packages))
    occupied.extend((xy(v),max(float(v.get("drill",0)),float(v.get("diameter",0)))/2)
                    for tag in (".//signal/via",".//plain/hole") for v in doc["brd"].findall(tag))
    for page in loose._sheets(doc):
        nodes=loose._nodes(page)
        junctions={point(*xy(j)) for j in page["sch"].findall(".//segment/junction")}
        claims=defaultdict(set)
        for start,(a,tag) in nodes.items():
            if tag!="wire" or a in bad:
                continue
            for kind,ds,dp in shapes:
                for stop in _neighbors(start,ds):
                    b,t=nodes.get(stop,(None,None))
                    if not b or b==a or b in bad or (t!="wire" and stop not in junctions):
                        continue
                    for layer,table in layers.items():
                        for end,(name,degree,_) in table.items():
                            if name!=a or degree!=1:
                                continue
                            for other in _neighbors(end,dp):
                                found=table.get(other)
                                if not found or found[0]!=b:
                                    continue
                                # A trace may end inside a surviving pad away from its centre.
                                # Exclude even opposite-face overlaps conservatively.
                                if any(dist(p,q)<=radius for p in (end,other) for q,radius in occupied):
                                    continue
                                site=(layer,tuple(sorted((end,other))))
                                claims[tuple(sorted((start,stop)))].add((kind,site,t!="wire"))
        for group in claims.values():
            if len(group)!=1:
                continue
            kind,_,shared=next(iter(group))
            ref,basis=remnant._reference(kind,names)
            name="lost:"+ref if basis=="interior" else ""
            yield _alert(name,"paired schematic and copper vacancy",True,
                         kind=kind,sharedJunction=shared,matchedEndpoints=2,uniqueGap=bool(name))


def _roles(facts,parts,doc,bad):
    """Independent electrical evidence for a lone routed stub or a hidden THT gap."""
    devices=facts["devices"]
    unpaired=set()
    for ds,mark,pins in devices:
        chip=_pin_map(pins)
        a,b=chip.get("SDA"),chip.get("SCL")
        if a and b and a!=b:
            def bias(net):
                return [n for p in parts.values() if p["kind"]=="R" and net in dl.wires(p)
                        and dl.value(p) and 100<=dl.value(p)<=100000
                        for n in dl.wires(p)-{net} if dl.power(n)]
            x,y=bias(a),bias(b)
            if len(x)+len(y)==1:
                other,=(x or y)
                unpaired.add(frozenset((other,b if x else a)))
        if not dl._models(ds,mark,r"(?:\*|NE|SA|NA|LM)?555[A-Z]*"):
            continue
        ctrl=dl._pin(pins,"CV","CON","CONT","CTRL")
        ground=chip.get("GND","")
        if not ctrl or ctrl in bad or not vacancy.ground(ground) or any(
                ctrl in dl.wires(p) for p in parts.values()):
            continue
        signals=[s for s in doc["brd"].findall(".//signals/signal") if s.get("name")==ctrl]
        if len(signals)!=1 or len(signals[0].findall("contactref"))!=1:
            continue
        _,layers=remnant._routes(doc)
        if not any(n==ctrl and d==1 for t in layers.values() for n,d,_ in t.values()):
            continue
        names={p.get("name") for ext,tag in (("sch","part"),("brd","element")) for p in doc[ext].iter(tag)}
        ref,basis=remnant._reference("C",names)
        if basis!="interior":
            continue
        pitches={_axis(a,b) for lib in doc["sch"].findall(".//schematic/libraries/library")
                 for ds in lib.findall("devicesets/deviceset") if ds.get("prefix")=="C"
                 for gate in ds.findall("gates/gate") for sym in lib.findall("symbols/symbol")
                 if sym.get("name")==gate.get("symbol") and len(sym.findall("pin"))==2
                 for a,b in [tuple(map(xy,sym.findall("pin")))]}
        for page in loose._sheets(doc):
            nodes=loose._nodes(page)
            if any(nodes.get(q,(None,))[0]==ground for pt,node in nodes.items() if node==(ctrl,"wire")
                   for pitch in pitches if pitch for q in _neighbors(pt,pitch)):
                yield _alert("lost:"+ref,"timer control stub opposite return",True,
                             singleContact=True,capacitorPitch=True,uniqueGap=True)
                break
    if unpaired:
        for slot in thru._candidates(doc):
            if (slot["kind"]=="R" and not bad.intersection(slot["nets"])
                    and frozenset(slot["nets"]) in unpaired and slot["aligned"]):
                site="lost:"+slot["ref"] if slot["ref"] else ""
                yield _alert(site,"unpaired bus bias with aligned drilled vacancy",True,
                             matchedEndpoints=2,aligned=True,mateBias=True)


def inspect(before,after,wide=None):
    """Review preserved passive branches and remaining gaps without modifying either copy."""
    facts,parts,doc=analyze(after)
    previous=parts if before==after else analyze(before)[1]
    disputed=dl.disputed(doc)
    untouched={r for r,p in parts.items() if previous.get(r)==p and dl.joined(p)
               and not disputed.intersection(dl.wires(p))}
    alerts=list(_values(facts,parts,untouched,wide or {}))
    alerts.extend(_gaps(doc,disputed))
    alerts.extend(_roles(facts,parts,doc,disputed))
    return dict(alerts=alerts,scanned=len(untouched))
