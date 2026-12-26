"""Regrade sample trials from the on-disk snapshots. No CLI write operations."""
from pathlib import Path
from collections import Counter
import argparse
import json
import hashlib
from math import dist


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(p):
    return json.loads(p.read_bytes())


def canon(obj):
    if isinstance(obj,list):
        items=[canon(item) for item in obj]
        return sorted(items,key=repr) if all(isinstance(x,dict) for x in items) else items
    if isinstance(obj,dict):
        return {k:canon(obj[k]) for k in sorted(obj)}
    return round(obj,5) if isinstance(obj,float) else obj


def line(l):
    a,b=sorted((round(l[k+"X"],3),round(l[k+"Y"],3)) for k in ("start","end"))
    return l["layer"],l["net"],l["lineWidth"],a,b


def checked_cases(run):
    require(all(run.get(k) for k in ("initial","baseline","final")),"missing trial stage")
    require("prefill" in run and run.get("cases"),"no trials")
    original=run["baseline"]["drc"]["detailed"]
    seen=set()
    for case in run["cases"]:
        require(not case.get("rejected"),"case rejected")
        n={"single":1,"pair":2,"ground":1}.get(case["mode"])
        require(n and len(case.get("targets",[]))==n==len(case.get("solutions",[])),"unverified targets")
        for t in case["targets"]:
            require(t["primitiveId"] not in seen,"reused target")
            seen.add(t["primitiveId"])
            a=(t["startX"],t["startY"])
            b=(t["endX"],t["endY"])
            anchors=[tuple(x+(y-x)*f for x,y in zip(a,b)) for f in (.3,.7)]
            require(any(all(t[k]==s[k] for k in ("layer","net","lineWidth"))
                        and all(any(dist(p,q)<.02 for q in s["ends"]) for p in anchors)
                        for s in case["solutions"]),"bridge endpoints")
        bad=case["report"]["detailed"]
        after=case["post"]["detailed"]
        def opens(v):
            return sum(x["errorType"]=="No Connection" for x in v["violations"])
        require(bad["totalCount"]>original["totalCount"] and opens(bad)>=opens(original)+n,
                "missing DRC evidence of injected open")
        require(after["totalCount"]==original["totalCount"] and opens(after)==opens(original),
                "unresolved open")
    return run["cases"]


def copper(lines):
    """Compare covered intervals by net/layer/width. Keep duplicate lengths observable."""
    fixed=Counter()
    axes={}
    for item in lines:
        z,n,w,a,b=line(item)
        if a[0]!=b[0] and a[1]!=b[1]:
            fixed[z,n,w,a,b]+=1
            continue
        axis=0 if a[0]!=b[0] else 1
        start,end=a[axis],b[axis]
        require(start<end,"degenerate trace")
        cuts=axes.setdefault((z,n,w,axis,a[1-axis]),Counter())
        cuts[start]+=1
        cuts[end]-=1
    return fixed,{k:{p:x for p,x in changes.items() if x} for k,changes in axes.items()}


def drift(before,after,targets):
    source={x["primitiveId"]:x for x in before}
    chosen={x["primitiveId"] for x in targets}
    current={x["primitiveId"]:x for x in after}
    require(len(source)==len(before) and len(current)==len(after),"duplicate IDs")
    require(all(t==source.get(t["primitiveId"]) for t in targets),"selection drift")
    require(copper(before)==copper(after),"copper coverage changed")
    return sum(1 for k,x in source.items() if k not in chosen and
               (k not in current or line(x)!=line(current[k])))


def assess(folder):
    run=read(folder/"run.json")
    cases=checked_cases(run)
    original=run["initial"]
    reopened=read(folder/"again.json")["initial"]
    first=original["pcb"]
    targets=[]
    events=[]
    base=run["baseline"]
    for case in cases:
        targets.extend(case["targets"])
        events.append(dict(mode=case["mode"],gaps=len(case["targets"]),
                           open=case["report"]["detailed"]["totalCount"],
                           restored=case["post"]["detailed"]["totalCount"],
                           fills=[len(case[k]) for k in ("empty","filled")]))
    states=[base, run["final"], reopened]
    drift_counts=[]
    for i,state in enumerate(states):
        require(Counter(state["pcb"]["netNames"])==Counter(first["netNames"]),"network names")
        for k in ("components","pads","vias","outline"):
            require(canon(state["pcb"][k])==canon(first[k]),"board drift "+k)
        for k in ("components","wires","netFlags","netLabels"):
            require(canon(state["sch"][k])==canon(original["sch"][k]),"schematic drift "+k)
        require(canon(state["sch"]["netlist"]["nets"])==canon(original["sch"]["netlist"]["nets"]),"net drift")
        require(canon(state["pours"])==canon(original["pours"]),"pour boundary")
        require(canon(state["erc"]["violations"])==canon(original["erc"]["violations"]),"ERC drift")
        drift_counts.append(drift(first["lines"],state["pcb"]["lines"],targets if i else []))
        require(canon(original["drc"]["detailed"]["violations"])==canon(state["drc"]["detailed"]["violations"]),"DRC detail")
    counts=[state["drc"]["detailed"]["totalCount"] for state in [original,*states]]
    require(len(set(counts))==1 and all(c["restored"]==counts[0] for c in events),"DRC drift")
    # Distinguish multiple project files carrying identical board layouts.
    layout=sorted(line(l) for l in first["lines"])
    original_lines=Counter(map(line,first["lines"]))
    same_segments=all(Counter(map(line,state["pcb"]["lines"]))==original_lines for state in states)
    return dict(counts=first["counts"],pours=len(original["pours"]),fills=len(run["prefill"]),
                events=events,erc=[x["erc"]["totalCount"] for x in [original,*states]],drc=counts,
                layout=hashlib.sha256(json.dumps(layout).encode()).hexdigest(),reopened=True,
                unselectedLineChanges=drift_counts,unchangedOutsideSelection=not any(drift_counts),
                copperEquivalent=True,sameSegments=same_segments,
                strict=same_segments and not any(drift_counts),reopenedLines=len(reopened['pcb']['lines']),releaseReady=False)


def full_report(folder,archive):
    import zipfile
    archive_bytes=archive.read_bytes()
    mark=read(folder/"verified.json")
    require(mark["sessionsClosed"] and mark["source"]==hashlib.sha256(archive_bytes).hexdigest(),
            "archive drift or session check incomplete")
    summary={}
    with zipfile.ZipFile(archive) as bundle:
        for board in sorted(folder.glob("board*")):
            src=read(board/"source.json")
            require(src["sha"]==hashlib.sha256(bundle.read(src["name"])).hexdigest(),"sample drift")
            summary[board.name]=assess(board)
    require(summary,"no trials")
    return dict(sourceUnchanged=True, sessionsClosed=True,
                distinctLayouts=len(set(b["layout"] for b in summary.values())),boards=summary)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--archive",type=Path)
    a=p.parse_args()
    report=full_report(a.folder,a.archive) if a.archive else assess(a.folder)
    print(json.dumps(report,indent=2))
