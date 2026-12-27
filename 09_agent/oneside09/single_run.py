"""Common masked-model front end. Only damaged copies and authenticated observations enter here."""
from concurrent.futures import ProcessPoolExecutor
from single_inputs import b,analyze,read,sha,save,check,obj,packets,check_inputs
import blindwide
from counter import inspect_all
import chain
import cycle
import coupled
import device_panel as panel
from joint_scan import gate
from reaudit import inspect_input
import selective


def origin(data,replies):
    facts,parts,_=analyze(data)
    found={}
    sliced=packets(data)
    check(set(replies)==set(sliced),"masked inventory")
    for name,raw in sliced.items():
        members=blindwide.targets(raw)
        answer=replies[name]["answer"] or {}
        values=blindwide.base.estimates(answer,members)
        check(not set(found)&members,"repeated mask")
        found.update(values)
    wide=inspect_all(facts,parts,found)
    check(set(wide)==set(parts),"branch inventory")
    # Recompute damage independently of the model and without an unmasked initial prompt.
    local=inspect_input(data,wide)
    return dict(wide=wide,sites=local["sites"],candidate=False,preview=[],pending=[],trials=[])


def checked(root,k):
    data=read(root/"inbox"/k)
    check(sha(b._pack([sha(data[x]) for x in b._EXT]))[:24]==k,"changed inbox")
    return data


def run_one(root,key,replies):
    folder=root/"loops"/key
    if (folder/"single.json").exists():
        return
    if folder.exists():
        # Preserve an interrupted, unsealed attempt outside the active transaction.
        from uuid import uuid4
        archive=root/"abandoned"
        archive.mkdir(exist_ok=True)
        folder.rename(archive/(key+"-"+uuid4().hex))
    folder.mkdir()
    data=checked(root,key)
    prior=origin(data,replies)
    cache=root/"loop-physics"
    first=cycle.solve(data,prior,folder,folder,cache)
    prior_plan=coupled.solve(data,prior,first,folder,cache)
    baseline=panel.prepare(data,prior,{"B":prior_plan},folder,cache)
    save(folder/"branch.json",baseline)
    branch=selective.prepare(data,prior,baseline,folder,cache)
    requests={}
    mapping={}
    for name,where,entry in (("reviewA","examined",baseline),("reviewC","selected",branch)):
        p=entry["plan"]
        if p["proposal"] and not p["barriers"]:
            raw,_=chain.inspection(read(folder/where))
            if name=="reviewC" and branch["sameCandidate"] and "reviewA" in requests:
                check((folder/"reviewA").read_bytes()==raw,"review reuse drift")
                mapping[name]="reviewA"
            else:
                (folder/name).write_bytes(raw)
                requests[name]=sha(raw)
                mapping[name]=name
    save(folder/"single.json",dict(branch,requests=requests,mapping=mapping,
                                   rawProbe=prior["sites"],inputDevices=len(prior["wide"])))


def prepare(root,jobs):
    keys=check_inputs(root)["jobs"]
    check(set(keys)==set(jobs),"job inventory")
    (root/"loops").mkdir(exist_ok=True)
    with ProcessPoolExecutor(max_workers=5) as pool:
        tasks=[pool.submit(run_one,root,k,jobs[k]) for k in sorted(jobs)]
        for i,f in enumerate(tasks,1):
            f.result()
            if i%24==0:
                print("offline",i,flush=True)


def adjudicate(root,key,jobs):
    folder=root/"loops"/key
    base=obj(folder/"branch.json")
    branch=obj(folder/"single.json")
    data=checked(root,key)
    seen={}
    check(set(jobs)==set(branch["requests"]),"unexpected review")
    for name,where in (("reviewA","examined"),("reviewC","selected")):
        if name in branch["mapping"]:
            ticket=branch["mapping"][name]
            raw,screen=chain.inspection(read(folder/where))
            check(raw==(folder/ticket).read_bytes(),"review bytes differ")
            item=jobs[ticket]
            seen[name]=chain.verdict(screen,item["answer"])
    a=False
    if "reviewA" in seen:
        vote=seen["reviewA"]
        previous=dict(C=False,B=not vote["stop"])
        verdict=panel.decide(data,folder,{"dissent":[]},{"B":{"guards":[]}},base,previous,vote)
        a=verdict["C"]
    extra=jobs.get(branch["mapping"].get("reviewC"))
    result=selective.decide(data,folder,branch,a,extra)
    output=root/"loop-verdicts"
    for name in "ABC":
        if result[name]:
            target=read(folder/("selected" if name=="C" else "examined"))
            (output/key).mkdir(exist_ok=True)
            path=output/key/name
            if not path.exists():
                gate.snapshot(path,target)
            check(read(path)==target,"changed promotion")
    dest=output/(key+".json")
    if not dest.exists():
        save(dest,result)
    check(obj(dest)==result,"verdict drift")


def finish(root,jobs):
    (root/"loop-verdicts").mkdir(exist_ok=True)
    with ProcessPoolExecutor(max_workers=4) as pool:
        pending=[pool.submit(adjudicate,root,k,v) for k,v in sorted(jobs.items())]
        for i,task in enumerate(pending,1):
            task.result()
            if i%48==0:
                print("decisions",i,flush=True)
