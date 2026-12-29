"""Operational guard added after unsealing. Never alter experimental votes or auto-release a board."""
from collections import defaultdict
from batch_inputs import analyze
from cycle import ref
from compact_review import project
from evidence import part_evidence as evidence
import device_panel as panel
import chain


def quality(raw,answer):
    _,index=project(raw)
    if not answer or not chain.valid(answer):
        return ["no valid model result"]
    problems=[]
    alerts=answer["alerts"]
    by_ref=defaultdict(set)
    for item in alerts:
        by_ref[item["ref"]].add(item["kind"])
    if any({"common","value"}<=v for v in by_ref.values()):
        problems.append("same component reported equal and unequal")
    if len(alerts)>=8:
        problems.append("review saturated")
    if len(alerts)>=4 and alerts==list(index.values())[:len(alerts)]:
        problems.append("copied option prefix")
    return problems


def unverified(data,branch):
    """Conservative human checklist. A board can agree with itself and still be wrong."""
    _,parts,_=analyze(data)
    changed={ref(s) for s in branch["plan"]["edits"]}
    cards=evidence.inspect(data)
    uncertain=[]
    for r,p in sorted(parts.items()):
        if r in changed:
            continue
        proof=branch["proofs"].get(r)
        if proof and (proof.get("block") or proof.get("conflict")):
            uncertain.append(r)
            continue
        card=cards.get(r)
        if panel.certified(proof,p) or (card and card["selected"] and card["q"]==card["observed"]):
            continue
        uncertain.append(r)
    return uncertain


def checklist(data,branch,raw=None,answer=None):
    unknown=unverified(data,branch)
    issues=quality(raw,answer) if raw is not None else ["not reviewed"]
    if unknown:
        issues.append("verify untouched nominal values")
    return dict(wholeBoardRelease=False,reviewIssues=issues,checkUntouched=unknown)
