"""Opt-in engineering preview. Never assert an original designator from a numbering gap."""
import argparse
from pathlib import Path
import math

from functional import (review, scan, parse_pair, electrical_data, models,
                        insert, encode, persist, verify_geometry, pack)
from slots import templates, vacant, alternatives, place
from recover import number, library, connectivity



def propose(data, cards, dest):
    first = review(data, cards)
    if set(first["findings"]) != {"unresolved-wire"} or len(first["slots"]) != 1:
        return None
    slot = first["slots"][0]
    if slot["brd"] is None or len(slot["unused"]) != 1 or slot["basis"] != "ambiguous":
        return None
    ds = slot["unused"][0]
    value = library(dict(kind=slot["kind"], device=ds))
    if not value or not any(t["passed"] and math.isclose(number(value), t["value"])
                            for t in slot["test"]["trials"]):
        return None
    raw = parse_pair(data)
    doc = electrical_data(raw)
    parts, elements, *_ = connectivity(doc)
    ref = next((slot["kind"]+str(i) for i in range(90001, 99999)
                if slot["kind"]+str(i) not in parts.keys() | elements.keys()), None)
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
            for t, tr, c, d in alternatives(pcb, [x[3] for x in links]):
                if t == slot["brd"] and c == {a[0][0]} and d == {b[0][0]}:
                    anchors = [(pin,pad,n,seg) for (pin,pad,*_),(n,seg) in zip(links,(a[0],b[0]))]
                    options.append((part, sym, foot, sr, tr, anchors))
    # Reversing a nonpolar device is permitted here. Distinct library variants are not.
    if len({(o[0].get("library"), o[0].get("device")) for o in options}) != 1:
        return None
    part, sym, foot, sr, tr, anchors = options[0]
    for node in (part, foot):
        node.set("name", ref)
        node.set("value", value)
    sym.set("part", ref)
    place(sym, slot["sch"], sr)
    place(foot, slot["brd"], tr)
    insert(doc, {ref:(part, sym, foot, anchors)})
    output = encode(doc, raw)

    def passes(saved):
        verify_geometry(saved, [ref])
        post = scan(electrical_data(parse_pair(saved)), cards)
        return not post["issues"] and not post["simulation"]["weak"]

    if not passes(output):
        return None
    persist(dest, output, passes)
    return dict(provisional=ref, value=value, nets=slot["nets"], releaseReady=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for k in ("sch","brd","models","preview_directory"):
        parser.add_argument(k, type=Path)
    a = parser.parse_args()
    result = propose(dict(sch=a.sch.read_bytes(), brd=a.brd.read_bytes()), models(a.models), a.preview_directory)
    print(pack(result or dict(manual=True, releaseReady=False)).decode())
