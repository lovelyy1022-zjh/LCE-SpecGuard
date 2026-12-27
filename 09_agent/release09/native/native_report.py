"""Offline audit. Never pool localization with known-target editing."""
import argparse
import json

from native_release import HERE,directory,isolated,load,need,pair_verify
from native_value import TARGETS,verify as verify_nominal
from arb_journal import read,seal
from dual_grade import tagged


def nominal_trace(job,case):
    """Publish only the approved numeric resistor readings from the saved snapshots."""
    scale={"0.1K":100,"1K":1000,"10K":10000}
    ref=TARGETS[case][1]
    def value(snapshot):
        sch=snapshot["sch"]
        rows=[p["value"] for p in sch["netlist"]["rows"] if p["designator"]==ref]
        top=tagged(sch["components"],ref)
        board=tagged(snapshot["attrs"],ref)
        need(len(rows)==2 and rows[0]==rows[1]==top["value"]==
             top["otherProperty"]["Value"]==board["value"],"readback disagreement")
        return scale[rows[0]]
    tip=seal(load(job/"known.json"))
    observed=[]
    for name in ("write1","reopen1","write2","reopen2"):
        marker,record,_=read(job,name,tip)
        tip=seal(marker)
        if name.startswith("write"):
            observed.extend((value(record["before"]),value(record["after"])))
        else:
            observed.append(value(record))
    first,changed,cold,resume,reset,final=observed
    need(first==reset==final and changed==cold==resume and first!=changed,
         "unverified round trip")
    return dict(original=first,reopenedFault=cold,reopenedRestoration=final)


def review(prefix):
    with isolated():
        key=directory(prefix+"_keyboard")
        topology=pair_verify.verify(key)
        need(topology["case"]=="keyboard" and topology["source"]=="f5_1","unexpected design")
        need(load(key/"bound.json")["probe"] and topology["rollback"]==1 and
             topology["restarts"]==3,"missing deliberate interruption")
        signatures={topology["source"]:load(key/"written.json")["source"]}
        values=[]
        for case,expected in (("power","f10_1"),("logic","f10_0")):
            folder=directory(prefix+"_"+case)
            if case=="logic" and not folder.exists():
                continue
            value=verify_nominal(folder)
            need(value["source"]==expected,"wrong known-target design")
            value["ohms"]=nominal_trace(folder,case)
            values.append(value)
            signatures[expected]=load(folder/"known.json")["source"]
        need(len(set(signatures.values()))==len(signatures),"duplicate public design")
        # Injection and its readback. Each branch contributes one write and one cold
        # read. Rejection adds a cold read of the last accepted checkpoint.
        stages=2+2*len(topology["steps"])+topology["rollback"]
        receipt=dict(scope="native development replay",blind=False,release=False,
                     reusedPublicDesigns=len(signatures),sha256=signatures,
                     completedSessions=dict(topology=stages,
                                            knownNominal=sum(len(v["steps"]) for v in values)),
                     topology=topology,knownNominal=values)
        return json.loads(json.dumps(receipt,allow_nan=False))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("prefix",nargs="?",default="v1")
    modes=p.add_mutually_exclusive_group()
    modes.add_argument("--verify",action="store_true")
    modes.add_argument("--publish",action="store_true",help="create a new local summary once")
    args=p.parse_args()
    result=review(args.prefix)
    output=HERE/"summary.json"
    if args.verify:
        need(result==json.loads(output.read_bytes()),"summary mismatch")
        print("Verified native stages, selective rollback and known-value readbacks")
    elif args.publish:
        with output.open("x",encoding="utf-8") as stream:
            stream.write(json.dumps(result,indent=2,allow_nan=False)+"\n")
    else:
        print(json.dumps(result,indent=2,allow_nan=False))
