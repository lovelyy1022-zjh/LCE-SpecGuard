"""Paired R/C corruption on a new copy. Only the child process selects repairs."""
import argparse
import json
import subprocess
import sys
from urllib.request import urlopen

from native_batch import (HERE,native,OUT,need,manifest,upstream,directory,ready,load,
                          sha,atomic,editor,clone,native_record)
from native_bom_scan import PATH,SHA,parts,scan
from pair_base import READ,COMMON,fixture,read_copy
from arb_journal import seal
from loop_gate import same_readback,checks
from dual_grade import same_fault

sys.path.insert(0,str(HERE.parents[1]/"release09"/"native"))
from native_value import project

KEY="fresh4"
INJECT=[dict(ref="R1",old="10kΩ",new="20kΩ"),dict(ref="C9",old="10uF",new="100nF")]

BATCH=COMMON+fixture.MODIFY+r"""
if(schemas[0].page.length!==1)throw Error("single page required");
const before=await state();
for(const op of A.mod){
 const c=one(before.sch.components,op.ref);
 const p=one(before.attrs,op.ref);
 const b=one(await eda.pcb_PrimitiveComponent.getAll(),op.ref);
 const pads=one(before.pcb.components,op.ref).pads;
 const rows=before.sch.netlist.rows.filter(x=>x.designator===op.ref);
 if(!p.uniqueId||c.uniqueId!==p.uniqueId||b.primitiveLock||rows.length!==2||
    c.value!==op.old||p.value!==op.old||c.otherProperty?.Value!==op.old||
    pads.length!==2||!rows.every(r=>r.uniqueId===p.uniqueId&&r.value===op.old&&r.net&&
      pads.some(t=>String(t.padNumber)===String(r.pinNumber)&&t.net===r.net)))
    throw Error("invalid component identity");
}
for(const op of A.mod)await alter(op,null);
return {before,after:await state()};
"""


def vendor(fetch=False):
    source=manifest()[KEY]
    path=native.isolate(directory(KEY)/"vendor.tsv")
    if fetch and not path.exists():
        url="https://raw.githubusercontent.com/{}/{}/{}".format(source["repo"],source["pin"],PATH)
        with urlopen(url,timeout=40) as f:
            data=f.read(1_000_000)
        parts(data)
        with path.open("xb") as out:
            out.write(data)
    raw=path.read_bytes()
    need(sha(raw)==SHA,"vendor hash changed")
    return raw


def expected(state,ops):
    for op in ops:
        state=project(state,op["ref"],op["old"],op["new"])
    return state


def suggest(current):
    raw=vendor()
    proc=subprocess.run([sys.executable,"-B","-X","utf8",str(HERE/"native_bom_scan.py")],
                        input=json.dumps(dict(state=current,list=raw.hex())).encode(),
                        capture_output=True,check=True)
    proposal=json.loads(proc.stdout)
    need(proposal==scan(current,parts(raw)),"unverified proposal")
    return proposal


def lock():
    return dict(source=manifest()[KEY]["sha256"],vendor=SHA,
                scanner=sha((HERE/"native_bom_scan.py").read_bytes().replace(b"\r\n",b"\n")),
                task=sha((HERE/"native_bom_trial.py").read_bytes().replace(b"\r\n",b"\n")),
                inject=seal(INJECT))


def run(job):
    cli=ready()
    data=upstream(KEY)
    parts(vendor())
    job.mkdir()
    atomic(job,"lock",lock())
    path=clone(job,data)
    print("nominal injection",flush=True)
    with editor(cli,path) as call:
        trial=call("set_multiple",BATCH,mod=INJECT)
    damaged=native_record(path)
    atomic(job,"injection",dict(state=trial,handle=damaged))
    path=clone(job,read_copy(job,damaged))
    print("scan reopened record",flush=True)
    with editor(cli,path) as call:
        current=call("cold_nominal",READ)
        proposal=suggest(current)
        atomic(job,"plan",dict(state=current,prediction=proposal))
        mods=proposal["ops"]
        need(0<len(mods)<=6,"unsupported repair scope")
        print("apply",len(mods),flush=True)
        edit=call("correct_multiple",BATCH,mod=mods)
    written=native_record(path)
    atomic(job,"mutation",dict(state=edit,handle=written))
    path=clone(job,read_copy(job,written))
    print("verify after cold reopen",flush=True)
    with editor(cli,path) as call:
        final=call("final_compare",READ)
    same_readback(current,edit["before"])
    same_readback(expected(current,mods),edit["after"])
    same_readback(edit["after"],final)
    post=suggest(final)
    atomic(job,"result",dict(state=final,handle=native_record(path),after=post,
                             release=False,complete=not post["ops"]))
    native.sessions(cli)


def verify(job):
    end=load(job/"result.json")
    need(load(job/"lock.json")==lock() and not end["release"],"trial changed")
    need(sha(upstream(KEY))==lock()["source"],"source changed")
    trial=load(job/"injection.json")
    plan=load(job/"plan.json")
    mutation=load(job/"mutation.json")
    for x in (trial,mutation,end):
        read_copy(job,x["handle"])
    base=trial["state"]["before"]
    current=plan["state"]
    final=end["state"]
    need(not suggest(base)["ops"],"control mismatch")
    same_readback(expected(base,INJECT),trial["state"]["after"])
    same_readback(trial["state"]["after"],current)
    prediction=suggest(current)
    need(prediction==plan["prediction"],"scan drift")
    repairs=prediction["ops"]
    need(sorted(repairs,key=lambda v:v["ref"])==
         sorted([dict(ref=d["ref"],old=d["new"],new=d["old"]) for d in INJECT],
                key=lambda v:v["ref"]),"inexact locations")
    same_readback(current,mutation["state"]["before"])
    same_readback(expected(current,repairs),mutation["state"]["after"])
    same_readback(mutation["state"]["after"],final)
    same_fault(base,final)
    need(suggest(final)==end["after"] and not end["after"]["ops"] and end["complete"],
         "unresolved residual")
    return dict(lock=lock(),source=KEY,path=PATH,covered=prediction["covered"],
                devices=prediction["devices"],sites=len(INJECT),exact=len(repairs),
                changes=INJECT,complete=True,release=False,coldReopens=2,
                checks=[list(checks(s)) for s in [base,current,final]],unselectedStable=True,
                closingSHA256=seal(end))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("phase",choices=("run","verify","grade","fetch"))
    parser.add_argument("--name",default="assembly1")
    args=parser.parse_args()
    native.OUT=OUT
    need(OUT==OUT.resolve(),"unexpected output redirect")
    job=directory(args.name)
    if args.phase=="fetch":
        vendor(True)
    else:
        if args.phase=="run":
            run(job)
        receipt=verify(job)
        if args.phase=="verify":
            need(receipt==json.loads((HERE/"bom_summary.json").read_bytes()),"summary drift")
        print(json.dumps(receipt))
