"""Reproducible multi-document trace repair on headless editor copies."""
import argparse
from collections import Counter
from itertools import combinations
from math import dist
import sys

from samples import (HERE, LcedaCli, clone, directory, editor, load, need, save, sha, source, SURVEY)
sys.path.insert(0, str(HERE.parents[1] / "net09" / "native"))
from grade_matrix import canon, drift, line


def ends(t):
    return [(t[k + "X"], t[k + "Y"]) for k in ("start", "end")]


def axis(t):
    a, b = ends(t)
    if a == b:
        return None
    if abs(a[0] - b[0]) < 1e-8:
        return 0, round(a[0], 7)
    if abs(a[1] - b[1]) < 1e-8:
        return 1, round(a[1], 7)
    return None


def select(pcb):
    """One long, unambiguous axis per signal net. Give inner layers priority."""
    pool = []
    counts = Counter((x["layer"], x["net"], axis(x)) for x in pcb["lines"])
    for x in pcb["lines"]:
        n, z = x["net"], x["layer"]
        if not n or n.upper().startswith(("GND","VCC","VDD","+","-","VBAT")):
            continue
        if z not in (1, 2, 15, 16) or not (0 < x["lineWidth"] < 24):
            continue
        if not axis(x) or counts[z, n, axis(x)] != 1 or not 100 <= dist(*ends(x)) <= 1800:
            continue
        pool.append(x)
    pool.sort(key=lambda x: (-dist(*ends(x)), x["primitiveId"]))
    result = []
    for layer in (16, 15, 2, 1, None, None):
        candidate = next((x for x in pool if (layer is None or layer == x["layer"])
                          and x["net"] not in {y["net"] for y in result}), None)
        if candidate:
            result.append(candidate)
        if len(result) >= 4:
            break
    need(result, "no test site")
    return result


def diagnose(damaged):
    """Use only damaged lines and native DRC. Require an unambiguous facing pair."""
    tracks = damaged["pcb"]["lines"]
    errors = damaged["drc"]["detailed"]["violations"]
    opens = {v["obj1"] for v in errors if v["errorType"] == "No Connection"
             and v["obj1Type"] == "Track"}
    groups = {}
    for t in tracks:
        if axis(t) and t["net"] and t["layer"] in (1, 2, 15, 16):
            groups.setdefault((t["layer"], t["net"], t["lineWidth"], axis(t)), []).append(t)
    used, repairs = set(), []
    for (layer, net, width, fixed), group in groups.items():
        if len(group) != 2:
            continue
        def position(pt):
            return pt[1-fixed[0]]
        a, b = sorted(group, key=lambda t:min(map(position, ends(t))))
        p, q = max(ends(a), key=position), min(ends(b), key=position)
        ids = {a["primitiveId"], b["primitiveId"]}
        if position(p) >= position(q) or not max(width, 20) <= dist(p, q) <= 800:
            continue
        # Some documents have disconnected graphic tracks absent from native
        # DRC. Retain evidence counts rather than treating them as verified opens.
        # Reject a proposed gap with a pad, via or third same-layer line endpoint
        # already terminating at either of the proposed join points.
        contacts = [(x["x"],x["y"]) for x in damaged["pcb"]["pads"] + damaged["pcb"]["vias"]]
        contacts.extend(point for t in tracks if t["layer"] == layer and t["primitiveId"] not in ids
                        for point in ends(t))
        if any(dist(pt, c) <= 1 for pt in (p,q) for c in contacts):
            continue
        repairs.append(dict(net=net, layer=layer, lineWidth=width, ends=[list(p),list(q)],
                            anchors=[a,b], evidence=len(ids & opens)))
        used.update(ids)
    need(len(repairs) <= 6 and opens <= used, "unsupported or incomplete pairing")
    need(len({x["net"] for x in repairs}) == len(repairs), "ambiguous net")
    return sorted(repairs, key=lambda r:(r["layer"],r["net"]))


EDIT = r"""
if(schemas.length || pcbs.length!==2)throw Error("expected standalone PCB pair");
const result=[];
for(const doc of pcbs){
  A.pcbUuid=doc.uuid;
  const planned=A.byId[doc.uuid];
  if(!planned?.length)throw Error("missing document plan");
  await onBoard();
  await guard();
  const lines=await eda.pcb_PrimitiveLine.getAll();
  const verify=t=>{
    const live=lines.find(x=>x.primitiveId===t.primitiveId);
    const keys=["startX","startY","endX","endY","net","lineWidth","layer"];
    if(!live||live.getState_PrimitiveLock()||!keys.every(k=>live[k]===t[k]))throw Error("trace drift");
  };
  const add=async(t,p,q)=>{
    await guard();
    const seg=await eda.pcb_PrimitiveLine.create(t.net,t.layer,...p,...q,t.lineWidth);
    if(!seg?.primitiveId)throw Error("create");
  };
  if(A.breaks){
    planned.forEach(verify);
    await guard();
    if(!await eda.pcb_PrimitiveLine.delete(planned.map(x=>x.primitiveId)))throw Error("cut");
    for(const [j,t] of planned.entries()){
      const pos=f=>[t.startX+f*(t.endX-t.startX),t.startY+f*(t.endY-t.startY)];
      await add(t,pos(0),pos(.28+.03*j));await add(t,pos(.59+.02*j),pos(1));
    }
  }else{
    planned.forEach(r=>r.anchors.forEach(verify));
    for(const r of planned)await add(r,...r.ends);
  }
  const fills=await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  await persist();
  const pcb=await board();
  result.push({uuid:doc.uuid,pcb,fills:fills.length,pours:(await eda.pcb_PrimitivePour.getAll()).map(
    v=>({net:v.net,layer:v.layer,primitiveId:v.primitiveId})),drc:await drc()});
}
return {schematics:schemas.length,boards:result};
"""


def by_doc(survey):
    need(survey["schematics"] == 0 and len(survey["boards"]) == 2, "wrong survey")
    result = {x["uuid"]:x for x in survey["boards"]}
    need(len(result)==2, "duplicate document")
    return result


def run(args):
    job = directory(args.name)
    job.mkdir(parents=True)
    cli = LcedaCli(tmp=job / "cli")
    data, before = source(cli, args.index)
    baseline = load(directory(args.survey + str(args.index)) / "survey.json")
    docs = by_doc(baseline)
    choice = {k: select(v["pcb"]) for k,v in docs.items()}
    save(job / "baseline.json", baseline)
    save(job / "selection.json", choice)
    print(job.name, "cut", [len(v) for v in choice.values()], flush=True)
    path = clone(job, data)
    with editor(cli, path) as call:
        damaged = call("inject", EDIT, byId=choice, breaks=True)
    save(job / "damaged.json", damaged)
    original = path.read_bytes()
    print(job.name, "diagnose", [x["drc"]["detailed"]["totalCount"] for x in damaged["boards"]], flush=True)
    stage = clone(job, original)
    with editor(cli, stage) as call:
        reopened = call("confirm", SURVEY)
        save(job / "confirm.json", reopened)
        plan = {k:diagnose(v) for k,v in by_doc(reopened).items()}
        save(job / "plan.json", plan)
        print(job.name, "repair", [len(v) for v in plan.values()], flush=True)
        need(all(len(choice[k]) == len(p) for k,p in plan.items()), "unexplained count")
        repaired = call("repair", EDIT, byId=plan, breaks=False)
    save(job / "repaired.json", repaired)
    print(job.name, "reopen", flush=True)
    with editor(cli, stage) as call:
        final = call("final", SURVEY)
    save(job / "final.json", final)
    need(path.read_bytes() == original and before == source(cli, args.index)[1], "input drift")
    save(job / "receipt.json", dict(index=args.index, archive=before, original=sha(original),
         damaged=path.stem, stage=stage.stem, final=sha(stage.read_bytes()), sessionsClosed=True))
    print(job.name, "captured", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("index", type=int, choices=(0,2))
    parser.add_argument("--survey", default="survey")
    run(parser.parse_args())
