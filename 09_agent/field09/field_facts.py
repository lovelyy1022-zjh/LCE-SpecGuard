"""Translate an EAGLE file pair into the bounded circuit-only input."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]/"src"), str(HERE.parent/"witness09")]
import anchors
from slots import reference
from lce_specguard.field_constraints import quantity, verify_constraints


def clean(s):
    if re.fullmatch(r"[a-zA-Z0-9_+.$!/()#:%*~\[\]Ωμµ -]{0,48}",s) and "://" not in s:
        return s
    return "alias"+sha256(s.encode()).hexdigest()[:10]


def read(folder):
    return {k:(folder/("board."+k)).read_bytes() for k in ("sch","brd")}


def analyze(pair):
    raw = anchors.parse_pair(pair)
    doc = anchors.electrical_data(raw)
    parts,elements,nets,wanted,actual,pins = anchors.connectivity(doc)
    passive = {}
    devices = []
    pads = defaultdict(dict)
    for (ref,pad),net in wanted.items():
        pads[ref][pad] = (net, sorted(n for n,_ in actual[ref,pad]))
    for ref in sorted(parts.keys() & elements.keys()):
        p,e = parts[ref],elements[ref]
        if not pads[ref]:
            continue
        if re.fullmatch("[RC][0-9]+[A-Za-z]?",ref) and len(pads[ref])==2:
            passive[ref] = dict(kind=ref[0], sch=p.get("value",""), pcb=e.get("value",""),
                                library=p.get("deviceset",""), pkg=e.get("package",""), pads=pads[ref],
                                ambiguous=any(r==ref and pad not in pads[ref] and a
                                              for (r,pad),a in actual.items()))
        else:
            devices.append([clean(p.get("deviceset","")),clean(p.get("value","")),
                            [[clean(k),clean(v)] for k,v in sorted(pins[ref].items())]])
    vacancies = set()
    status = "ok"
    try:
        for kind,s,t,ns,lib,ds,dev,pkg in anchors.candidates(doc):
            ref,basis = reference(kind, parts.keys()|elements.keys())
            vacancies.add((kind,ref or "?",basis,tuple(sorted(clean(n) for n in ns)),clean(pkg)))
    except (KeyError, ValueError, TypeError, AttributeError, StopIteration, IndexError, AssertionError):
        status = "unresolved"
    rows = [[ref,clean(p["sch"]),clean(p["pcb"]),clean(p["library"]),clean(p["pkg"]),
             *[[clean(k),clean(n),[clean(j) for j in a]] for k,(n,a) in sorted(p["pads"].items())]]
            for ref,p in passive.items()]
    facts = dict(passives=rows, devices=devices, vacancies=sorted(vacancies),geometry=status)
    return facts,passive,raw


def library_value(p):
    # Only explicit nominal devicesets, never a package number or peer vote.
    pattern = (r"([0-9]+(?:\.[0-9]+)?[kKM]?)(?:OHM|ohm)" if p["kind"]=="R" else
               r"([0-9]+(?:\.[0-9]+)?[pPnNuUµ][fF])")
    m = re.fullmatch(pattern+r"(?:[-_ (].*)?",p["library"])
    return m[1] if m else None


def structural(parts):
    findings = {}
    for ref,p in parts.items():
        if p["ambiguous"]:
            continue
        for pad,(net,actual) in p["pads"].items():
            if not actual:
                findings["open:"+ref+"."+pad] = net
        a,b = (quantity(p[k],p["kind"]) for k in ("sch","pcb"))
        nominal = library_value(p)
        fixed = quantity(nominal,p["kind"])
        if a is None or b is None:
            continue
        if a!=b:
            findings["value:"+ref] = p["sch"] if fixed is None or fixed==a else None
        elif fixed is not None and fixed!=a:
            findings["common:"+ref] = nominal
    return findings


def model_sites(answer):
    return {item["kind"]+":"+item["ref"]+("."+item["pad"] if item["kind"]=="open" else "")
            for item in answer["alerts"]}


def decide(facts,parts,answer):
    audit = verify_constraints(parts,answer["rules"])
    findings = structural(parts)
    raw = model_sites(answer)
    gaps = {ref for kind,ref,basis,nets,pkg in facts["vacancies"] if ref!="?"}
    uncertain = []
    for site in sorted(raw-set(findings)):
        typ,ref = site.split(":",1)
        if typ=="common" and ref in audit and audit[ref]["agrees"] and audit[ref]["state"]=="outside":
            findings[site] = None
        elif typ=="lost" and ref in gaps:
            findings[site] = None
        else:
            uncertain.append(site)
    # Unreported violations and unresolved geometry are review items, not permission to write.
    for ref,row in audit.items():
        if row["state"]=="outside" and not any(k+":"+ref in findings for k in ("value","common")):
            uncertain.append("range:"+ref)
    if gaps and not any("lost:"+ref in findings for ref in gaps):
        uncertain.append("vacancy")
    if facts["geometry"]!="ok" or not answer["function"] or not answer["rules"]:
        uncertain.append("insufficient evidence")
    return findings,audit,uncertain
