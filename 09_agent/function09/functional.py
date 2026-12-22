"""Bounded fixed-point repair. Publish only a fresh copy after independent re-analysis."""
import argparse
from pathlib import Path

from modules import classify, compare, number
from slots import locate
from recover import (apply, check, coupled, electrical, electrical_data, encode, features, holes,
                     insert, load_envelope, loose, models, pack, parse_pair, persist, structural,
                     verify_geometry)
from safe_review import anomalies


def scan(doc, cards):
    base = structural(doc)
    if base:
        return dict(issues=base, repairs={k:v for k,v in base.items() if v}, phase="connectivity")
    info = features(doc)
    slots, candidates = locate(doc, info)
    regular = holes(doc)
    if regular:
        candidates = regular
    if candidates:
        changes = {"lost:"+r: ("insert", r) for r in candidates}
        return dict(issues=changes, repairs=changes, phase="placement", candidates=candidates, slots=slots)
    sim = coupled(info, cards)
    changes, why = electrical(info, sim)
    approved = {k:op for k,op in changes.items() if op and why.get(op[1]) == "library"}
    # Validate exactly one operation at a time. A value correction can change the next PDN solve.
    suspects = {}
    groups = classify(info)
    for r, family in groups.items():
        if family not in ("bus pull", "pull-up", "indicator"):
            continue
        x = info[r]
        if x["kind"] != "R" or 120 <= number(x["value"]) <= 100000:
            continue
        test = compare("R", x["nodes"], info, [x["value"]])
        if any(t["value"] == number(x["value"]) and not t["passed"] for t in test["trials"]):
            suspects[r] = test
            changes.setdefault("common:"+r, None)
    if slots or loose(doc) or anomalies(doc):
        changes["unresolved-wire"] = None
    return dict(issues=changes, repairs=approved, phase="electrical", slots=slots, modules=groups,
                simulation=sim, connected=len(info), loads=load_envelope(info), suspects=suspects)


def review(data, cards, dest=None, limit=8):
    check(0 <= limit <= 16, "iteration cap")
    findings, history, rebuilt = {}, [], []
    out = dict(findings=findings, steps=history, reconstructed=rebuilt, slots=[],
               written=False, releaseReady=False)
    current = data
    for step in range(limit+1):
        raw = parse_pair(current)
        doc = electrical_data(raw)
        state = scan(doc, cards)
        if state.get("slots"):
            out["slots"] = state["slots"]
        if "simulation" in state:
            for key in ("modules", "simulation", "connected", "loads", "suspects"):
                out[key] = state[key]
        findings.update(state["issues"])
        out["residual"] = sorted(state["issues"])
        if not state["issues"]:
            break
        if step == limit or not state["repairs"]:
            out["stop"] = "limit" if step == limit else "manual review"
            return out
        key = sorted(state["repairs"])[0]
        if any(x["site"] == key for x in history):
            out["stop"] = "cycle"
            return out
        op = state["repairs"][key]
        history.append(dict(site=key, phase=state["phase"], pending=sorted(state["issues"])))
        if op[0] == "insert":
            ref = op[1]
            insert(doc, {ref:state["candidates"][ref]})
            rebuilt.append(ref)
        else:
            apply(doc, {key:op})
        after = encode(doc, raw)
        if op[0] not in ("insert", "both"):
            after["sch"] = current["sch"]
        current = after
    if not history or dest is None or out["simulation"]["weak"]:
        return out

    def passed(saved):
        verify_geometry(saved, rebuilt)
        post = scan(electrical_data(parse_pair(saved)), cards)
        return not post["issues"] and not post["simulation"]["weak"]

    if passed(current):
        persist(dest, current, passed)
        out["written"] = True
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("sch", "brd", "models"):
        p.add_argument(name, type=Path)
    p.add_argument("--repair-copy", type=Path)
    a = p.parse_args()
    raw = dict(sch=a.sch.read_bytes(), brd=a.brd.read_bytes())
    print(pack(review(raw, models(a.models), a.repair_copy)).decode())
