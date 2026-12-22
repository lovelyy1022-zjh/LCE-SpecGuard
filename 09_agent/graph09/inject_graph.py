"""Multi-edit regression with exact delta checks, isolated rollback and negative controls."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile

from logic_graph import HERE, require, read
from catalog_scale import sha, manifest, save, encode, canonical
from trial_manual import REAL, private_inputs
from trial_graph import OLD
from copy_scale import PLAN, edit, changes, assess, compare_copy
from contracts_graph import inspect

# Deliberately keep all twelve previous faults as longitudinal controls.
SINGLE = PLAN[:12] + [
    (0,"remove",("R3",),"I2C_SDA:missing_pullup"),
    (0,"replace",("R4","33k"),"I2C_SCL:bad_resistor"),
    (0,"wire",("U3","1","3V3"),"U3.1:return"),
    (0,"wire",("U3","7","3V3"),"U3.7:return"),
    (0,"wire",("U3","8","VBUS"),"U3.8:supply"),
    (1,"wire",("U3","5","3V3"),"U3.5:address"),
    (1,"wire",("U3","2","GND"),"U3.2:mode"),
    (1,"wire",("U3","1","3V3"),"U3.1:return"),
    (1,"wire",("U3","7","3V3"),"U3.7:return"),
    (1,"replace",("R3","33k"),"I2C_SDA:bad_resistor"),
    (2,"wire",("U2","4","GND"),"U2.4:reset"),
    (2,"wire",("U1","6","PWM_T"),"U1.2:timing_pair"),
    (2,"wire",("U2","2","LFO_T"),"U2.2:timing_pair"),
    (2,"wire",("U1","5","GND"),"U1.5:control_grounded"),
    (2,"wire",("U2","5","GND"),"U2.5:control_grounded"),
    (2,"wire",("U4","4","GND"),"U4.4:supply_grounded"),
    (2,"swap",("U1","U2","6"),"U1.6,U2.6:pad_mismatch"),
    (2,"swap",("U1","U2","7"),"U1.7,U2.7:pad_mismatch"),
]
DOUBLE = [(0,1),(0,2),(1,4),(2,3),(12,13),(14,16),
          (6,7),(6,17),(7,18),(19,21),(20,17),
          (8,9),(9,10),(10,22),(23,24),(25,26),(27,22)]
TRIPLE = [(0,2,4),(6,7,19),(8,9,22)]
CONTROL = [(i,"reorder",(),None) for i in range(3)] + [
    (i,"replace",(ref,value),None) for i,ref in [(0,"R3"),(0,"R4"),(1,"R3")] for value in ("2.2k","6.8k")]


def variants():
    for i,item in enumerate(SINGLE):
        yield "legacy" if i<12 else "new",[item]
    for combo in DOUBLE+TRIPLE:
        yield "combined",[SINGLE[i] for i in combo]
    for item in CONTROL:
        yield "control",[item]


def transaction(folder,source,steps,review):
    folder.mkdir()
    data = source.read_bytes()
    work = folder/"work.json"
    work.write_bytes(data)
    touched = []
    try:
        for _,op,args,_ in steps:
            before = read(work)
            after = deepcopy(before)
            edit(after,op,args)
            require(before!=after,"empty mutation")
            work.write_bytes(encode(after))
            require(read(work)==after,"serialization")
            touched.append(changes(before,after,op,args))
        results = review(read(work))
        (folder/"variant.json").write_bytes(work.read_bytes())
        return dict(changes=touched,results=results,restored=sha(source))
    finally:
        work.write_bytes(data)
        require(work.read_bytes()==data==source.read_bytes(),"rollback drift")


def delta(before,after,expected):
    added = after-before
    return dict(wanted=sorted(expected),found=sorted(added&expected),missed=sorted(expected-added),
                unexpected=sorted(added-expected),lost=sorted(before-after))


def regression(store,dest):
    prior = store.parents[1]/"manual09/private"
    original = read(prior/"copies.json")
    require(sha(prior/"copies.json")==read(OLD/"freeze.json")["copies"] and
            original==private_inputs(prior),"original drift")
    dest.mkdir()
    rows = []
    for i,(group,steps) in enumerate(variants()):
        n = steps[0][0]
        layout = steps[0][1]=="swap"
        require(all(k==n and (op=="swap")==layout for k,op,_,_ in steps),"incompatible variants")
        folder = prior/"copies"/REAL[n]
        schematic = folder/"input.json"
        pcb = folder/"pcb.json"
        b = read(schematic)
        if layout:
            require(compare_copy(b,read(pcb))["state"]=="matched","layout unavailable")
        wanted = {f for *_,f in steps if f}
        require(len(wanted)==(0 if group=="control" else len(steps)),"overlap")
        def evaluate(value):
            result = {}
            for arm,engine in [("previous",assess),("current",inspect)]:
                before = engine(b,read(pcb) if layout else None)[0]
                after = engine(b,value)[0] if layout else engine(value)[0]
                result[arm] = delta(before,after,wanted)
            return result
        item = transaction(dest/f"v{i:02d}",pcb if layout else schematic,steps,evaluate)
        item.update(group=group,project=n+1,layout=layout)
        rows.append(item)
    require(original==private_inputs(prior),"source changed")
    save(dest/"details.json",rows)
    summary = dict(cases=len(rows),projects=len(REAL),restored=len(rows),source=sha(prior/"copies.json"),
                   layoutVariants=sum(x["layout"] for x in rows),plan=canonical(list(variants())),
                   code={f:sha(HERE/f) for f in ["inject_graph.py","contracts_graph.py"]})
    for arm in ("previous","current"):
        summary[arm] = {}
        for group in ("legacy","new","combined","control","all"):
            items = [x["results"][arm] for x in rows if group=="all" or x["group"]==group]
            summary[arm][group] = dict(variants=len(items),
                **{k:sum(len(x[k]) for x in items) for k in ("wanted","found","missed","lost","unexpected")},
                exact=sum(not (x["missed"] or x["unexpected"] or x["lost"]) for x in items))
    save(dest/"seal.json",dict(files=manifest(dest),summary=summary))
    return summary


def replay(store):
    dest = store/"injected-v2"
    seal = read(dest/"seal.json")
    require(seal["files"]=={k:v for k,v in manifest(dest).items() if k!="seal.json"},"tamper")
    with tempfile.TemporaryDirectory(dir=store) as tmp:
        other = Path(tmp)/"second"
        summary = regression(store,other)
        require(read(other/"seal.json")==seal,"replay drift")
        return summary


if __name__=="__main__":
    store = Path(sys.argv[1])
    result = replay(store) if "--replay" in sys.argv else regression(store,store/"injected-v2")
    for arm in ("previous","current"):
        print(arm,result[arm])
