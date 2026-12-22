"""Freeze before inference. Blind files contain neither source values nor injection positions."""
import sys
import time
from pathlib import Path
from root_engine import HERE,pack,need,inspect_board,transact,verify
from blind import bind,cases,oracle
from trial_board import (MODEL,MODELS,OPTIONS,WARM,legacy,check,api,decode,prior,sources,shape,
                         snapshot,manifest,load,save_file,sha,canonical)

LOCK=HERE/"freeze.json"


def code():
    return {**sources(),**{f"09_agent/root09/{name}.py":sha(HERE/(name+".py"))
            for name in ("blind","root_engine","trial_root")}}


def request(raw):
    lines=["判断有无越界。SI单位，容差端点，返回JSON state合格、故障或未知。",
           "按端点顺序取a,b。给定激励x。divider测xb/(a+b),x/(a+b)；filter测1/(2πab),x/a；"
           "feedback测x(1+a/b),x/b；sink测x/a。"]
    for r,p in sorted(raw["parts"].items()):
        lines.append(f"{r} {' '.join(p['nodes'])} {p['value']:.7g} ±{p['tol']*100}%")
    for n,q in sorted(raw["ports"].items()):
        lines.append(f"{n} {q['mode']} {' '.join(q['terminals'])} x={q['drive']} "+
                     " ".join(f"{l:.7g}~{h:.7g}" for l,h in q["limits"]))
    return dict(messages=[dict(role="user",content="\n".join(lines))],
       format=legacy.schema(state=["合格","故障","未知"]),stream=False,think=False,keep_alive="5m",options=OPTIONS)


def generate(folder):
    folder.mkdir()
    labels={}
    for k,b,key in cases():
        save_file(folder/(k+".json"),b)
        labels[k]=key
    return labels


def freeze(p):
    archive=p.parents[1]
    historical,requests=prior(archive)
    old=archive/"board09/private"
    last=load(HERE.parent/"board09/freeze.json")
    need(manifest(old/"inputs")==last["inputs"] and
         sha(old/"seal.json")==load(HERE.parent/"board09/paired.json")["seal"] and
         manifest(old/"measured")==load(old/"seal.json")["files"],"prior set drift")
    seen={shape(b) for b in historical}
    for case in last["tasks"].values():
        seen.add(case["shape"])
        requests.add(case["requestHash"])
    need(len(requests)==1361 and not LOCK.exists() and not (p/"measured").exists(),"used trial")
    labels=generate(p/"inputs")
    tasks={}
    for k,y in labels.items():
        b=load(p/"inputs"/(k+".json"))
        sig,r=shape(snapshot(b)),canonical(request(b))
        need(sig not in seen and r not in requests and oracle(b,y)==set(y["faults"].values()),"leak "+k)
        seen.add(sig)
        requests.add(r)
        tasks[k]=dict(shape=sig,requestHash=r)
    save_file(p/"key.json",labels)
    save_file(LOCK,dict(code=code(),tasks=tasks,labels=canonical(labels),inputs=manifest(p/"inputs"),
        priorBoards=238,priorRequests=1361,model=MODEL,digest=MODELS[MODEL],options=OPTIONS,retries=0,
        metric="12 clean, 12 single, 12 double including six same-branch compensating pairs. "
               "Count distinct faulty branches and changed sites separately. Strict success requires all faulty "
               "branches reported, exact target set, no collateral changes, passing independent interval check. "
               "Also report original numerical values restored. Locked parts and abstentions stay in denominator."))
    print(sha(LOCK))


def validate(p,stamp):
    cfg=load(LOCK)
    need(sha(LOCK)==stamp and code()==cfg["code"] and manifest(p/"inputs")==cfg["inputs"],"trial drift")
    return cfg


def run(p,stamp):
    cfg=validate(p,stamp)
    out=p/"measured"
    out.mkdir()
    save_file(out/"runtime.json",dict(version=api("version"),digest=check(MODEL)))
    try:
        need(api("chat",dict(model=MODEL,**WARM))["done"],"warmup")
        for k,meta in cfg["tasks"].items():
            b=load(p/"inputs"/(k+".json"))
            req=request(b)
            need(canonical(req)==meta["requestHash"],"request drift")
            path=out/k
            path.mkdir()
            save_file(path/"source.json",bind(b))
            transact(path/"source.json",path/"result")
            save_file(path/"primary.json",inspect_board(bind(b),True))
            t=time.monotonic()
            try:
                reply=api("chat",dict(model=MODEL,**req))
            except Exception as e:
                reply=dict(error=type(e).__name__)
            seconds=time.monotonic()-t
            save_file(path/"answer.json",dict(request=req,reply=reply,seconds=seconds))
            print(k,round(seconds,2),reply.get("done_reason","error"),flush=True)
    finally:
        api("generate",dict(model=MODEL,keep_alive=0))
    validate(p,stamp)
    save_file(p/"seal.json",dict(freeze=stamp,files=manifest(out)))


def score(p,stamp):
    cfg=validate(p,stamp)
    out=p/"measured"
    keys=load(p/"key.json")
    need(load(p/"seal.json")==dict(freeze=stamp,files=manifest(out)) and
         canonical(keys)==cfg["labels"] and keys.keys()==cfg["tasks"].keys(),"seal")
    rows=[]
    for k,y in keys.items():
        path=out/k
        b=load(p/"inputs"/(k+".json"))
        pre=bind(b)
        need(pre==load(path/"source.json"),"source")
        report=load(path/"result/report.json")
        after=load(path/"result/board.json")
        verify(pre,after,report)
        truth=oracle(b,y)
        expected=set(y["faults"])
        a=set(report["failed"])
        selected=set(report["selected"])
        primary=load(path/"primary.json")
        need(primary==inspect_board(pre,True),"primary")
        primary=set(primary["failed"])
        log=load(path/"answer.json")
        need(log["request"]==request(b),"question")
        ans=decode(MODEL,log["request"],log["reply"]).get("state","invalid")
        ok=bool(truth) and bool(selected) and a==truth and not oracle(dict(b,parts=after["parts"]),y)
        strict=ok and expected==selected
        exact=strict and all(after["parts"][r]["value"]==y["original"][r]["value"] for r in expected)
        rows.append(dict(case=k,positions=len(expected),branches=len(truth),hits=len(a&truth),extra=len(a-truth),
            primaryHits=len(primary&truth),primaryCorrect=bool(primary)==bool(truth),primaryDetected=bool(primary&truth),
            detected=bool(a&truth),correct=bool(a)==bool(truth),parts=len(b["parts"]),unassessed=len(report["unassessed"]),
            truth=sorted(expected),selected=sorted(selected),sites=len(selected&expected),functional=ok,strict=strict,
            exact=exact,action=report["action"],collateralSites=len(selected-expected),model=ans,
            modelCorrect=ans==("故障" if truth else "合格"),modelHits=bool(truth) and ans=="故障",
            invalid=ans not in ("故障","合格"),seconds=log["seconds"]))
    def totals(group):
        return dict(n=len(group),**{k:round(sum(r[k] for r in group),3) for k,x in rows[0].items()
                    if isinstance(x,(int,float))})
    return dict(freeze=stamp,seal=sha(p/"seal.json"),runtime=load(out/"runtime.json"),
        all=totals(rows),groups={str(i):totals([r for r in rows if r["positions"]==i]) for i in range(3)}),rows


if __name__=="__main__":
    action,p=sys.argv[1],Path(sys.argv[2])
    if action=="freeze":
        freeze(p)
    elif action=="examples":
        generate(p)
        need(manifest(p)==load(LOCK)["inputs"],"case drift")
    elif action=="run":
        run(p,sys.argv[3])
    elif action=="score":
        print(pack(score(p,sys.argv[3])[0]).decode())
