"""Distinct generation, inference and scoring phases for public PCB copies."""
from hashlib import sha256
import argparse
import json
from pathlib import Path

from field_facts import HERE, analyze, read
from field_request import batch, dump, one, payload, sol
from field_repair import publish


def sha(b):
    return sha256(b).hexdigest()


def save(path,x):
    with path.open("x", encoding="utf8") as f:
        f.write(dump(x)+"\n")


def frozen_code():
    names = ["blind.py","sources.py","sources.json","field_request.py","field_facts.py",
             "field_repair.py","field_run.py","protocol.md","../graph09/reason72.py",
             "../../src/lce_specguard/field_constraints.py","../../src/lce_specguard/branch_checks.py"]
    return {n:sha((HERE/n).read_bytes().replace(b"\r\n",b"\n")) for n in names}


def prepare(root,sources):
    from sources import read_pairs
    from blind import prepare as inject
    brief = inject(read_pairs(sources),root)
    print(brief,flush=True)
    jobs = {}
    folder = root/"requests"
    folder.mkdir()
    for p in sorted((root/"inbox").iterdir()):
        pair = read(p)
        facts,_,_ = analyze(pair)
        body = payload(facts)
        jobs[p.name] = dict(request=sha(body),inputs={k:sha(v) for k,v in pair.items()})
        (folder/p.name).write_bytes(body)
    save(root/"plan.json",dict(code=frozen_code(),jobs=jobs,model=sol.MODEL,effort=sol.EFFORT,
                              seal=brief["seal"]))
    print("plan",sha((root/"plan.json").read_bytes()),"cases",len(jobs),
          "distinct prompts",len(set(v["request"] for v in jobs.values())),flush=True)


def plan(root):
    data = json.loads((root/"plan.json").read_bytes())
    if data["code"]!=frozen_code():
        raise ValueError("changed evaluation code")
    jobs = {}
    for name,item in data["jobs"].items():
        raw = (root/"requests"/name).read_bytes()
        pair = read(root/"inbox"/name)
        if sha(raw)!=item["request"] or {k:sha(v) for k,v in pair.items()}!=item["inputs"]:
            raise ValueError("input drift")
        jobs[name] = raw
    return jobs


def predict(root,jobs):
    out = root/"out"
    out.mkdir()
    for i,(name,raw) in enumerate(jobs.items(),1):
        data = read(root/"inbox"/name)
        if raw!=payload(analyze(data)[0]):
            raise ValueError("prompt drift")
        row = one(root/"receipts"/(name+".json"),raw,False)
        publish(data,row["answer"],out/name)
        if i%20==0:
            print("persisted",i,flush=True)
    save(root/"predictions.json",inventory(root))


def inventory(root):
    return {f.relative_to(root).as_posix():sha(f.read_bytes()) for base in ("out","receipts")
            for f in sorted((root/base).rglob("*")) if f.is_file()}


def main():
    p = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("stage",choices=("freeze","infer","predict","score"))
    p.add_argument("root",type=Path)
    p.add_argument("--sources",type=Path)
    p.add_argument("--send",type=int,default=0,help="exact cap of additional billed calls")
    a = p.parse_args()
    if a.stage!="infer" and a.send:
        p.error("--send only for infer")
    if a.stage=="freeze":
        if not a.sources:
            p.error("source directory required")
        prepare(a.root,a.sources)
        return
    jobs = plan(a.root)
    if a.stage=="infer":
        batch(jobs,a.root/"receipts",a.send)
    elif a.stage=="predict":
        predict(a.root,jobs)
    else:
        if inventory(a.root)!=json.loads((a.root/"predictions.json").read_bytes()):
            raise ValueError("prediction drift")
        from blind import score
        result = score(a.root,a.root/"out")
        if result["seal"]!=json.loads((a.root/"plan.json").read_bytes())["seal"]:
            raise ValueError("label drift")
        save(a.root/"score.json",result)
        print({k:v for k,v in result.items() if k not in ("rows","byKind","byBoard","residual")})


if __name__=="__main__":
    main()
