"""Blind repair with provisional IDs and separately re-read acceptance checks."""
import argparse
from pathlib import Path
import sys
import math

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "function09"))
from functional import (scan, structural, parse_pair, electrical_data, features, models, apply, insert,
                        encode, persist, verify_geometry, pack, check)
from recover import number, library, connectivity, coupled
from slots import templates, vacant, alternatives, place
from modules import compare
from planesense import hypotheses
from eagle_spice import quantity


def assemble(doc, slot):
    """Resolve a free site to one supported library variant. Never transfer a guessed reference."""
    if slot.get("brd") is None or len(slot.get("unused", [])) != 1:
        return None
    ds = slot["unused"][0]
    value = library(dict(kind=slot["kind"], device=ds))
    if not value or not any(t["passed"] and math.isclose(number(value), t["value"])
                            for t in slot["test"]["trials"]):
        return None
    parts, elements, *_ = connectivity(doc)
    occupied = parts.keys() | elements.keys()
    ref = next((slot["kind"]+str(i) for i in range(90001, 100000)
                if slot["kind"]+str(i) not in occupied), None)
    if not ref:
        return None
    sch, pcb, packages = vacant(doc)
    options = []
    for kind, part, sym, foot, links in templates(doc, packages):
        if kind != slot["kind"] or part.get("deviceset") != ds or foot.get("package") != slot["package"]:
            continue
        for s, sr, a, b in alternatives(sch, [x[2] for x in links]):
            if s != slot["sch"] or len(a) != 1 or len(b) != 1:
                continue
            if tuple(sorted((a[0][0],b[0][0]))) != slot["nets"]:
                continue
            for t,tr,c,d in alternatives(pcb,[x[3] for x in links]):
                if t == slot["brd"] and c == {a[0][0]} and d == {b[0][0]}:
                    anchors = [(pin,pad,n,seg) for (pin,pad,*_),(n,seg) in zip(links,(a[0],b[0]))]
                    options.append((part, sym, foot, sr, tr, anchors))
    if len({(o[0].get("library"), o[0].get("device")) for o in options}) != 1:
        return None
    part, sym, foot, sr, tr, anchors = options[0]
    for node in (part, foot):
        node.set("name", ref)
        node.set("value", value)
    sym.set("part", ref)
    place(sym, slot["sch"], sr)
    place(foot, slot["brd"], tr)
    return ref, (part, sym, foot, anchors)


def residuals(saved, cards, rebuilt):
    """Separate post-write gate. No baseline files, labels or review findings are inputs."""
    doc = electrical_data(parse_pair(saved))
    parts, elems, _, wanted, actual, _ = connectivity(doc)
    rejected = []
    for key in wanted.keys() | actual.keys():
        if key not in wanted or [n for n,_ in actual[key]] != [wanted[key]]:
            rejected.append("pad:"+str(key))
    for r in {a for a,_ in wanted}:
        if r not in elems or (parts[r].get("value") and parts[r].get("value") != elems[r].get("value")):
            rejected.append("pair:"+r)
    for r in rebuilt:
        if r not in elems or r not in parts:
            rejected.append("missing:"+r)
    if rejected:
        return rejected
    verify_geometry(saved, rebuilt)
    info = features(doc)
    for r,x in info.items():
        if not x["kind"]:
            continue
        target = library(x)
        if target and quantity(target) and not math.isclose(number(target),number(x["value"]),rel_tol=1e-6):
            rejected.append("fixed:"+r)
        # The unit check catches values outside the branch model even when both files agree.
        if x["kind"] == "C" and number(x["value"]) > .01:
            rejected.append("capacitance:"+r)
        if r in rebuilt:
            test = compare(x["kind"], x["nodes"], {k:v for k,v in info.items() if k!=r}, [x["value"]])
            if test["supported"] and not any(t["passed"] and math.isclose(t["value"], number(x["value"]))
                                            for t in test["trials"]):
                rejected.append("probe:"+r)
    sim = coupled(info,cards)
    rejected.extend("level:"+n for n in sim["weak"])
    rejected.extend("unmodelled:"+r for r in rebuilt if r not in sim["used"])
    return sorted(rejected)


def review(data,cards,dest=None,limit=8):
    check(0 <= limit <= 16,"iteration cap")
    current = data
    findings, steps, rebuilt = {}, [], []
    out = dict(findings=findings, written=False, steps=steps, reconstructed=rebuilt,
               slots=[], provisional=[], planes=[], releaseReady=False)
    for step in range(limit+1):
        raw = parse_pair(current)
        doc = electrical_data(raw)
        state = scan(doc,cards)
        if "simulation" in state and "simulation" not in out:
            out.update(simulation=state["simulation"], connected=state["connected"], loads=state["loads"])
        slots = state.get("slots",[])
        if slots:
            out["slots"] = slots
        changes = state["repairs"]
        issues = state["issues"]
        # Do not assume an interior numbering gap is the original ID for a non-array slot.
        candidate = None
        if len(slots) == 1 and (not changes or state["phase"] == "placement"):
            slot = slots[0]
            if slot["brd"] is None:
                out["planes"] = hypotheses(doc, features(doc), slot)
            elif set(issues) == {"unresolved-wire"} or slot.get("proposal"):
                candidate = assemble(doc,slot)
        if candidate:
            ref, nodes = candidate
            issues = changes = {"provisional:"+ref:("insert",ref)}
            state["candidates"] = {ref:nodes}
            out["provisional"].append(ref)
        findings.update(issues)
        out["residual"] = sorted(issues)
        if not issues:
            break
        if step == limit or not changes:
            out["stop"] = "limit" if step == limit else "manual review"
            return out
        key = sorted(changes)[0]
        if key in steps:
            out["stop"] = "cycle"
            return out
        op = changes[key]
        steps.append(key)
        if op[0] == "insert":
            insert(doc,{op[1]:state["candidates"][op[1]]})
            rebuilt.append(op[1])
        else:
            apply(doc,{key:op})
        after = encode(doc,raw)
        if op[0] not in ("insert","both"):
            after["sch"] = current["sch"]
        current = after
    if not steps:
        return out
    def passes(saved):
        out["residual"] = residuals(saved,cards,rebuilt)
        return not out["residual"]
    if passes(current) and dest is not None:
        persist(dest,current,passes)
        out["written"] = True
    return out


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    for k in ("sch","brd","models"):
        parser.add_argument(k,type=Path)
    parser.add_argument("--repair-copy",type=Path)
    a = parser.parse_args()
    print(pack(review(dict(sch=a.sch.read_bytes(),brd=a.brd.read_bytes()),
                      models(a.models),a.repair_copy)).decode())
