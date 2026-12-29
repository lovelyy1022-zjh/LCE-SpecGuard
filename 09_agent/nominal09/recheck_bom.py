"""Exploratory post-unseal replay. Reopen verified local repairs before consulting a registered BOM."""
import argparse
from collections import Counter
from pathlib import Path
import assembly_compare as assembly
from nominal_inputs import b,read,check,save,obj,sha
from nominal_flow import confirm
from nominal_run import checked,joint,nominal
from grade_new import verdict
from publish_nominal import issue


def replay(root,sources,supplement,output):
    confirm(root)
    contract,bills=assembly.registration(root,sources)
    check(contract==obj(supplement/"protocol.json"),"wrong source binding")
    check(obj(supplement/"sealed.json")==assembly.seal(supplement),"prior BOM drift")
    prior=obj(supplement/"receipts.json")
    output.mkdir(exist_ok=False)
    decisions={}
    for k,route in sorted(contract["routes"].items()):
        data=checked(root,k)
        folder=root/"loops"/k
        local=obj(folder/"case.json")["C"]["local"]
        state=read(folder/"joint/local") if local else data
        check(not local or joint.verified(data,state,local),"unverified local delta")
        edited={s.partition(":")[2].split(".")[0] for s in local}
        operations,after=assembly.solve_pair(state,bills[route["board"]])
        check(not set(operations)&edited,"target already edited")
        files=b._write_pair(output/k,after)
        again=b._seal_read(output/k,files)
        assembly.validate(state,again,operations)
        before=nominal.inspect(data)["rows"]
        reopened=nominal.inspect(state)["rows"]
        decisions[k]=dict(files=files,local=local,edits=sorted(operations),
            audit={r:[before[r]["state"],reopened[r]["state"]] for r in operations})
    check(len(decisions)==48,"BOM cohort")
    save(output/"decisions.json",decisions)
    check(decisions==obj(output/"decisions.json"),"decision drift")
    labels=assembly.verified_manifest(root)
    rows={}
    groups={"main":Counter(),"residual":Counter()}
    cache={}
    for k,t in decisions.items():
        label=labels["cases"][k]
        origin=label["origin"]
        if origin not in cache:
            gold=b._seal_read(root/"truth"/"originals"/origin,labels["originals"][origin])
            doc=b._parse(gold)
            cache[origin]=(gold,doc,b._view(doc)[0])
        gold,doc,view=cache[origin]
        truth=label["sites"]
        common={s[7:] for s in truth if s.startswith("common:")}
        final=b._seal_read(output/k,t["files"])
        good={r for r in t["edits"] if r in common and assembly.restored(final,doc,r)}
        prior_edits=set(prior[k]["assembly"]["edits"])
        local=root/"loops"/k/"joint/local"
        base=bool(t["local"] and truth and verdict(local,gold,view,truth,True)["ok"])
        equivalent=bool(truth and verdict(output/k,gold,view,truth,True)["ok"])
        promoted=obj(root/"loop-verdicts"/(k+".json"))["C"]["accepted"]
        counters=dict(cases=1,faults=int(bool(truth)),common=len(common),hits=len(good),
            wrong=len(t["edits"])-len(good),extra=len(good-prior_edits),lost=len(prior_edits-good),
            localEquivalent=int(base),combinedEquivalent=int(equivalent),
            gainedBoard=int(equivalent and not base),worse=int(base and not equivalent))
        groups[label["group"]].update(counters)
        rows[k]=dict(group=label["group"],local=t["local"],bom=t["edits"],audit=t["audit"],
                     promotedInMain=promoted,**counters)
    confirm(root)
    result=dict(groups=groups,rows=rows,seal=sha((output/"decisions.json").read_bytes()),
                phase="post-unseal diagnostic copies only",apiCalls=0)
    issue(Path(__file__).with_name("recheck.json"),result)
    print(groups)
    print("previously released",[(k,v) for k,v in rows.items() if v["promotedInMain"]])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","sources","supplement","output"):
        p.add_argument(name,type=Path)
    replay(**vars(p.parse_args()))
