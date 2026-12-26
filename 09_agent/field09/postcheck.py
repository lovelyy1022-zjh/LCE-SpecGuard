"""Supplemental, read-only scrutiny. Never changes frozen blind predictions."""
from collections import defaultdict
from fractions import Fraction
import re
from lce_specguard.branch_checks import check_branch
from lce_specguard.field_constraints import quantity, decimal, verify_constraints


def measured(parts,rules):
    """Enumerate isolated two-element relations on shared named nets.

    RC results use an ideal voltage step, and divider results an explicitly
    labelled rail. Additional IC pin loading and parasitics are unknown.
    """
    review = verify_constraints(parts,rules)
    nodes = defaultdict(list)
    values = {}
    for ref,p in parts.items():
        c = review[ref]
        if not (c["connected"] and c["agrees"] and c["test"]):
            continue
        ends = [net for net,_ in p["pads"].values()]
        values[ref] = quantity(p["sch"],p["kind"])
        for n,other in (ends,ends[::-1]):
            nodes[n].append((ref,other))
    rows = []
    ground = {"GND","AGND","DGND","PGND","0"}
    for mid,edges in sorted(nodes.items()):
        if mid.upper() in ground or len(edges)!=2:
            continue
        for (r,src),(other,ret) in (edges,edges[::-1]):
            if (parts[r]["kind"]!="R" or ret.upper() not in ground or src.upper() in ground
                    or src==mid or len({src,mid,ret})!=3):
                continue
            contacts = {"R":[src,mid]}
            spec = dict(nodes=[src,mid,ret])
            unit = None
            if parts[other]["kind"]=="C":
                contacts["capacitor"] = [mid,ret]
                spec.update(kind="rc",capacitor=decimal(values[other])+" pF",unit="s")
                unit = "s"
            else:
                v = re.fullmatch(r"\+?(\d{1,2})(?:V(\d{1,2})|(?:\.(\d{1,2}))?V)",src.upper())
                if not v:
                    continue
                voltage = v[1]+"."+(v[2] or v[3] or "0")
                contacts["lower"] = [mid,ret]
                spec.update(kind="divider",supply=voltage+" V",lower=decimal(values[other])+" ohm",unit="V")
                unit = "V"
            spec["range"] = ["0","1000000000000"]
            result = check_branch(spec,dict(id=r+"+"+other,connections=contacts,
                                           resistance=decimal(values[r])+" ohm"))
            if not result["pass"]:
                continue
            # Compare against the envelope of inferred component constraints.
            a,b = review[r].get("range"),review[other].get("range")
            bounds = None
            if a and b:
                x,y = map(Fraction,a)
                u,v = map(Fraction,b)
                if unit=="s":
                    bounds = [x*u/10**12,y*v/10**12]
                elif y+u>0 and x+v>0:
                    bounds = [Fraction(voltage)*u/(y+u), Fraction(voltage)*v/(x+v)]
            rows.append(dict(refs=[r,other],kind=spec["kind"],unit=unit,actual=result["value"],
                roles=[review[k]["role"] for k in (r,other)],
                inferredBounds=list(map(str,bounds)) if bounds else None,
                within=(bounds[0]<=Fraction(result["value"])<=bounds[1]) if bounds else None))
    return rows


def release_holds(facts,rows,answer,*,trusted_schematic=False,changes=()):
    """Conservative downstream guard for copies outside this benchmark.

    Receiving a copy for manual review and authorizing production are separate
    decisions. This gate only flags reasons to stop, never writes a board.
    """
    stops = []
    if not answer or not answer.get("rules") or not answer.get("function"):
        stops.append("missing model evidence")
    if not rows or any(x.get("state")!="inside" or not x.get("agrees") or not x.get("connected")
                       or not x.get("test") for x in rows.values()):
        stops.append("unverified branches")
    if facts.get("geometry")!="ok" or facts.get("vacancies"):
        stops.append("geometry unresolved")
    if not trusted_schematic and any(x.startswith(("open:","value:")) for x in changes):
        stops.append("source authority unverified")
    return stops
