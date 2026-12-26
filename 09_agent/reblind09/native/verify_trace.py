"""Independent local acceptance. An incomplete run or unverified copy fails closed."""
import argparse
from collections import Counter
import json
import re

from samples import LcedaCli, directory, isolate, load, need, sha, source
from traces import by_doc, canon, diagnose, drift, line, select
from grade_matrix import copper


def same_protected(a, b):
    for key in ("components", "pads", "vias", "outline"):
        need(canon(a["pcb"][key]) == canon(b["pcb"][key]), "drift " + key)
    need(Counter(a["pcb"]["netNames"]) == Counter(b["pcb"]["netNames"]), "nets")
    need(a["pcb"]["counts"]["arcs"] == b["pcb"]["counts"]["arcs"], "arcs")
    need(canon(a["pours"]) == canon(b["pours"]), "pour identity")


def defects(state):
    result = state["drc"]["detailed"]
    need(result["totalCount"] == len(result["violations"]), "incomplete native DRC")
    return result["violations"]


def signature(board):
    """Electrical line geometry up to translation. Keep board copies grouped."""
    items = [line(x) for x in board["pcb"]["lines"]]
    x = min(row[3][0] for row in items)
    y = min(row[3][1] for row in items)
    rel = lambda p: (round(p[0]-x, 2), round(p[1]-y, 2))
    normalized = sorted((z,n,w,rel(p),rel(q)) for z,n,w,p,q in items)
    return sha(json.dumps(normalized).encode())


def normalized(segments):
    return {x["primitiveId"]:line(x) for x in segments}


def accepted(original, damage, live, repaired, final, selected, proposed):
    need(selected == select(original["pcb"]), "selection changed")
    need(not diagnose(original), "proposal on intact document")
    need(proposed == diagnose(live), "changed proposal")
    need(len(selected) == len(proposed) > 0, "missing solution")
    before = original["pcb"]["lines"]
    not_chosen = [x for x in before if x not in selected]
    need(len(not_chosen)+len(selected)==len(before), "unknown selected")
    add = [dict(primitiveId="extra"+str(i), net=p["net"], layer=p["layer"],
                lineWidth=p["lineWidth"], startX=p["ends"][0][0], startY=p["ends"][0][1],
                endX=p["ends"][1][0], endY=p["ends"][1][1]) for i,p in enumerate(proposed)]
    base = defects(original)
    anchors = {x["primitiveId"] for p in proposed for x in p["anchors"]}
    need(len(anchors) == 2*len(proposed), "overlapping proposals")
    for state in (damage, live, repaired, final):
        same_protected(original, state)
    for state in (damage, live):
        tracks = state["pcb"]["lines"]
        current = normalized(tracks)
        need(len(current)==len(tracks), "duplicate damaged ID")
        need(set(current)-set(normalized(before)) == anchors, "unexpected target scope")
        need(all(current.get(k)==v for k,v in normalized(not_chosen).items()), "non-target injection")
        need(len(tracks) == len(before)+len(selected), "injection count")
        need(copper(tracks) != copper(before) and copper(tracks+add)==copper(before),
             "inexact bridge geometry")
        keep = [x for x in defects(state) if x["errorType"] != "No Connection"]
        need(canon(keep) == canon(base), "unexpected new violation")
    need(normalized(damage["pcb"]["lines"])==normalized(live["pcb"]["lines"]), "fault changed")
    need(len(defects(damage)) == len(defects(live)), "open count changed")
    strict = []
    for state in (repaired, final):
        actual = state["pcb"]["lines"]
        need(not diagnose(state), "residual geometric proposal")
        need(canon(defects(state))==canon(base), "DRC not restored")
        need(drift(before,actual,selected)==0, "unselected traces")
        strict.append(Counter(map(line,actual))==Counter(map(line,before)))
    need(normalized(repaired["pcb"]["lines"])==normalized(final["pcb"]["lines"]), "reopen drift")
    counts = [len(defects(s)) for s in (original, damage, live, repaired, final)]
    return dict(counts=original["pcb"]["counts"], cuts=len(selected),
                layers=sorted(t["layer"] for t in selected),
                drc=counts, opensWithTrackEvidence=sum(p["evidence"]>0 for p in proposed),
                fillCalls=[damage["fills"],repaired["fills"]], geometry=True,
                sameSegments=all(strict), unselectedUnchanged=True, reopened=True,
                releaseReady=False)


def assess(job):
    receipt = load(job / "receipt.json")
    index = receipt["index"]
    need(receipt["sessionsClosed"] is True, "session receipt")
    cli = LcedaCli(tmp=job / "cli")
    need(source(cli, index)[1]==receipt["archive"], "archive hash")
    for name, key in (("damaged","original"), ("stage","final")):
        label = receipt[name]
        need(re.fullmatch("SpecGuard-Copy-[a-f0-9]{12}", label), "copy name")
        data = isolate(job / label / (label+".eprj2")).read_bytes()
        need(sha(data)==receipt[key], "copy changed")
    stages = [by_doc(load(job / (k+".json"))) for k in
              ("baseline","damaged","confirm","repaired","final")]
    choices, plan = (load(job/(k+".json")) for k in ("selection","plan"))
    keys = set(stages[0])
    need(all(set(x)==keys for x in [choices, plan, *stages]), "document set")
    rows = [accepted(*(s[k] for s in stages), choices[k],plan[k]) for k in stages[0]]
    layouts = len({signature(b) for b in stages[0].values()})
    return dict(documents=rows, distinctRoutingLayouts=layouts, archiveUnchanged=True,
                damagedUnchanged=True, sessionsClosed=True, schematicAvailable=False)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("job")
    print(json.dumps(assess(directory(parser.parse_args().job))))
