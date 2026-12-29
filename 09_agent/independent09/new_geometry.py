"""Joint inverse search. Unproven values and non-unique poses remain review copies."""
from fractions import Fraction
from math import dist
import re
from trial_inputs import analyze
import device_limits as dl
from geo_rebuild import alternatives, templates, xy, pose
from joint_scan import gate, marked
from reaudit import verify_delta
import gap_release
import landing_single as old
import remnant
import thru


def unused(doc, packages):
    installed = {(p.get("library"),p.get("deviceset"),p.get("device",""))
                 for p in doc["sch"].findall(".//parts/part")}
    for m in thru._models(doc,packages):
        if m["model"] not in installed:
            yield dict(m,drilled=True)
    for kind,part,inst,element,links in templates(doc,packages):
        key = part.get("library"),part.get("deviceset"),part.get("device","")
        pkg = packages[key[0],element.get("package")]
        if key in installed or len(pkg)!=1 or pkg[0].find("pad") is not None:
            continue
        pads = {p.get("name"):p for p in pkg[0].findall("smd")}
        if len(pads)!=2 or set(pads)!={p[1] for p in links}:
            continue
        yield dict(model=key,part=part,inst=inst,element=element,mapping=links,
                   kind=kind,pkg=element.get("package"),pads=pads,drilled=False)


def physical(doc,m,nets,packages,layers,holes,free):
    links = m["mapping"]
    if m["drilled"]:
        for t,tr,a,b in alternatives(holes,[x[3] for x in links]):
            if ((a[0],b[0])==nets and min(a[1],b[1])==1
                    and all(free(x[0],x[2],m["pads"][k[1]]) for x,k in zip((a,b),links))):
                yield t,tr,(a[2],b[2]),int(a[1]==1)+int(b[1]==1),False
        return
    group = packages[m["model"][0],m["pkg"]][0]
    blocks = list(old.vacancy._obstacles(doc,packages))
    for t,tr,points,count,plane in old._witnesses(
            doc,layers,links,nets,group,old._tails(doc,layers),blocks,True):
        side = "16" if tr.startswith("M") else "1"
        obstacles = list(gap_release._occupied(doc,packages,side))
        if any(dist(pt,q)<=radius+.12 for pt in points for q,radius in obstacles):
            continue
        if all(pose(link[3],{"rot":tr},t)==p for link,p in zip(links,points)):
            yield t,tr,points,count,plane


def slots(doc):
    if len(doc["sch"].findall(".//sheets/sheet"))!=1:
        return
    packages,layers = remnant._routes(doc)
    _,holes,free = thru._copper(doc)
    drawing = old._drawing(doc)
    names = {node.get("name") for root,tag in (("sch","part"),("brd","element"))
             for node in doc[root].iter(tag)}
    disputed = dl.disputed(doc)
    for m in unused(doc,packages):
        kind = m["kind"]
        words = " ".join((*m["model"],m["pkg"]))
        if re.search("POL|TANT|ELECTRO|POT|THERM|TRIM|DIODE|ELCO|BATT",words,re.I):
            continue
        if any(old.rebuild.clue(kind,x) for x in (*m["model"],m["pkg"])):
            continue
        ref,basis = remnant._reference(kind,names)
        if basis=="temporary" or not gap_release._binding(doc,m):
            continue
        links = m["mapping"]
        for center,rot,a,b in alternatives(drawing,[x[2] for x in links]):
            nets = (a[0],b[0])
            # A contested global net may support a conditional preview only if both
            # free symbol ends and both exact trace junctions survive. Never use a plane.
            dispute = bool(disputed.intersection(nets))
            if (a[0]==b[0] or (dispute and (a[2],b[2])!=("wire","wire"))
                    or not {a[2],b[2]}.intersection(("wire","junction","direct"))
                    or any(dist(xy(i),center)<.15 for i in doc["sch"].findall(".//instances/instance"))):
                continue
            actual = [(k,pad,x[0],x[1]) for (k,pad,*_),x in zip(links,(a,b))]
            for t,tr,pts,count,plane in physical(doc,m,nets,packages,layers,holes,free):
                if any(dist(xy(e),t)<.3 for e in doc["brd"].findall(".//elements/element")):
                    continue
                if dispute and plane:
                    continue
                # Non-polar pin swaps preserve electrical identity. Report any
                # centre convention and retain the candidate only for review.
                key = (m["model"],t,tr.startswith("M"),
                       tuple(sorted((p[3],p[0],q) for p,q in zip((a,b),pts))))
                yield key,dict(m,ref=ref,basis=basis,nets=nets,center=center,rot=rot,t=t,tr=tr,
                               plane=plane,dispute=dispute,links=actual,leaves=count,shared=False,weak=True)


def domain(facts,parts,slot):
    result = old._domain(facts,parts,slot,{"wide":{}})
    if result:
        q,reason,alternatives_,hard = result
        return q,reason,alternatives_,hard
    k = slot["kind"]
    a,b = slot["nets"]
    if k=="C" and ((dl.power(a) and dl.ground(b)) or (dl.power(b) and dl.ground(a))):
        values = (100000,10000,1000000)
        feasible = tuple(q for q in values if not any(rule["violation"] or rule.get("conditional")
                         for rule in dl.rules(facts,parts,slot["ref"],k,(a,b),q)))
        if feasible:
            return feasible[0],"rail bypass range",feasible,False
    return None


def propose(data):
    facts,parts,doc = analyze(data)
    choices = {}
    for key,slot in slots(doc):
        pick = domain(facts,parts,slot)
        if pick:
            choices.setdefault(key,[]).append((slot,pick))
    evidence = dict(candidates=len(choices),materialized=False,alternatives=0)
    if len(choices)!=1:
        return None,evidence
    family, = choices.values()
    slot,(q,reason,domain_,hard) = min(family,key=lambda x:(x[0]["rot"] not in ("R0","R90"),x[0]["rot"],x[0]["tr"]))
    r = slot["ref"]
    copy = gate.assemble(doc,{},dict(slot,value=marked(Fraction(str(q)),r[0])))
    restored = analyze(copy)[1].get(r)
    if (not restored or dl.value(restored)!=q or dl.wires(restored)!=set(slot["nets"])
            or verify_delta(data,copy,["lost:"+r])):
        return None,evidence
    return copy,dict(evidence,materialized=True,alternatives=len(domain_),ref=r,
                     drilled=slot["drilled"],plane=slot["plane"],role=reason,
                     prescribed=bool(hard),contested=slot["dispute"],orientations=len(family),basis=slot["basis"])


def verified(data,copy):
    fresh,info = propose(data)
    return bool(info["materialized"] and fresh==copy)
