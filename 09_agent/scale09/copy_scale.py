"""Differential checks on isolated exported snapshots. No editor API, no write to source."""
from copy import deepcopy
from pathlib import Path
import sys
from catalog_scale import (BME, TP, TIMER, MCU, EXTRA, VOLTS, limit, identify, encode, sha,
                           read, save, require, manifest, documents)
from trial_manual import REAL, private_inputs
from trial_scale import LOCK
from scale import electrical
from copycheck import compare_copy

# Each tuple names the source, edit, exact scope, and *new* finding expected.
PLAN = [
    (0,"remove",("R4",),"I2C_SCL:missing_pullup"),
    (0,"replace",("R3","22k"),"I2C_SDA:bad_resistor"),
    (0,"remove",("C3","C6"),"3V3:missing_decoupling"),
    (0,"wire",("U3","2","GND"),"U3.2:mode"),
    (0,"wire",("U3","5","3V3"),"U3.5:address"),
    (0,"wire",("U3","6","VBUS"),"U3.6:io_voltage"),
    (1,"remove",("R3",),"I2C_SDA:missing_pullup"),
    (1,"wire",("U3","8","VBUS"),"U3.8:supply"),
    (2,"remove",("C8",),"VCC:missing_decoupling"),
    (2,"wire",("U4","8","GND"),"U4.8:disabled"),
    (2,"wire",("U1","4","GND"),"U1.4:reset"),
    (2,"swap",("U1","U2","5"),"U1.5,U2.5:pad_mismatch"),
    (0,"replace",("R4","3.3k"),None),
    (1,"replace",("R3","4.7k"),None),
    (2,"reorder",(),None),
]


def bus_review(board):
    """Only resolve an unpopulated two-endpoint I2C net with confirmed I/O domain."""
    result = electrical(board)
    sensors, hosts = set(), set()
    for part in board["components"]:
        pn = identify(part)
        pins = {str(p["pinNumber"]):p["net"] for p in part["pins"]}
        ref = part["designator"]
        if pn==BME and pins["6"]==pins["2"]=="3V3" and pins["1"]==pins["7"]=="GND":
            sensors.update([ref+".3",ref+".4"])
        if pn==MCU and all(pins.get(k)=="3V3" for k in ("24","36","48")):
            hosts.update([ref+".42",ref+".43"])
    for net in board["nets"]:
        key = net["net"]
        endpoints = set(net["pins"])
        if (result.get(key)=="pending" and len(endpoints)==2 and endpoints&sensors and endpoints&hosts
                and (key.upper().endswith("SCL") or key.upper().endswith("SDA"))):
            expected = (".4",".42") if key.upper().endswith("SCL") else (".3",".43")
            if next(iter(endpoints&sensors)).endswith(expected[0]) and next(iter(endpoints&hosts)).endswith(expected[1]):
                result[key] = "missing_pullup"
    return result


def assess(board, pcb=None):
    findings = {net+":"+v for net,v in bus_review(board).items() if v not in ("pass","pending")}
    notes = []
    for part in board["components"]:
        ref = part["designator"]
        pn = identify(part)
        pins = {str(p["pinNumber"]):p["net"] for p in part["pins"]}
        if pn==BME:
            for pin,field,reason in [("6","io","io_voltage"),("8","vdd","supply")]:
                state = limit(BME,field,VOLTS.get(pins[pin]))
                if state=="outside":
                    findings.add(ref+"."+pin+":"+reason)
                elif state=="pending":
                    notes.append(ref+"."+pin+":unknown_supply")
            if pins["2"]=="GND":
                findings.add(ref+".2:mode")
            elif pins["2"]==pins["6"] and pins["5"]==pins["6"] and pins["6"]:
                findings.add(ref+".5:address")
            elif pins["2"]!=pins["6"] or pins["5"]!="GND":
                notes.append(ref+":verify_straps")
        elif pn==TP and pins["8"]=="GND":
            findings.add(ref+".8:disabled")
        elif pn==TIMER and pins["4"]=="GND":
            findings.add(ref+".4:reset")
        elif pn==MCU:
            for at,ft in EXTRA[MCU]["ft"].items():
                if not ft and pins[at]:
                    notes.append(ref+"."+at+":check_source_against_4V_absolute_max")
    if pcb is not None:
        diff = compare_copy(board,pcb)
        if diff["state"]=="mismatch":
            findings.add(",".join(diff["different"])+":pad_mismatch")
    return findings,sorted(notes)


def one(items,field,value):
    item, = [v for v in items if v[field]==value]
    return item


def edit(value, op, args):
    parts = value["components"]
    at = lambda ref: one(parts,"designator",ref)
    if op=="remove":
        for ref in args:
            part = at(ref)
            for pin in part["pins"]:
                one(value["nets"],"net",pin["net"])["pins"].remove(ref+"."+pin["pinNumber"])
            parts.remove(part)
    elif op=="replace":
        ref,resistance = args
        at(ref).update(value=resistance,name="RES")
    elif op=="wire":
        ref,num,net = args
        pin = one(at(ref)["pins"],"pinNumber",num)
        address = ref+"."+num
        one(value["nets"],"net",pin["net"])["pins"].remove(address)
        one(value["nets"],"net",net)["pins"].append(address)
        pin["net"] = net
    elif op=="swap":
        first,second,num = args
        x,y = [one(at(r)["pads"],"padNumber",num) for r in (first,second)]
        # Flat pads have no owner. Resolve only if the old (number, net) is unique.
        a,b = [one([v for v in value["pads"] if v["padNumber"]==num],"net",p["net"]) for p in (x,y)]
        x["net"],y["net"] = y["net"],x["net"]
        a["net"],b["net"] = b["net"],a["net"]
    elif op=="reorder":
        parts.reverse()
    else:
        raise ValueError(op)


def changes(before,after,op,args):
    def index(data):
        result = {}
        for part in data["components"]:
            ref = part["designator"]
            field = "pins" if "pins" in part else "pads"
            result[ref] = {k:v for k,v in part.items() if k!=field}
            for pin in part[field]:
                result[ref+"."+str(pin.get("pinNumber",pin.get("padNumber")))] = pin
        for net in data.get("nets",[]):
            result["net/"+net["net"]] = net
        for i,pad in enumerate(data.get("pads",[])):
            result["flat/"+str(i)] = pad
        result["other"] = {k:v for k,v in data.items() if k not in ("components","nets","pads")}
        return result
    a,b = index(before),index(after)
    changed = {k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}
    allowed = set()
    if op=="replace":
        allowed = {args[0]}
        require(b[args[0]]==dict(a[args[0]],name="RES",value=args[1]),"unexpected replacement")
    if op=="wire":
        key = ".".join(args[:2])
        allowed = {key,"net/"+a[key]["net"],"net/"+args[2]}
        require(b[key]==dict(a[key],net=args[2]),"unexpected pin")
    if op=="remove":
        for ref in args:
            allowed.add(ref)
            for k,pin in a.items():
                if k.startswith(ref+"."):
                    allowed.update([k,"net/"+pin["net"]])
    if op=="swap":
        allowed = {r+"."+args[2] for r in args[:2]}
        nets = {a[k]["net"] for k in allowed}
        allowed.update(k for k,p in a.items() if k.startswith("flat/") and p["net"] in nets
                       and p["padNumber"]==args[2])
        require(len(allowed)==4 and all(b[k]==dict(a[k],net=(nets-{a[k]["net"]}).pop())
                                       for k in allowed),"unexpected swap")
    require(changed==allowed,"unselected change")
    if "nets" in after:
        expected = sorted((p["net"],c["designator"]+"."+p["pinNumber"])
                          for c in after["components"] for p in c["pins"] if p["net"])
        require(expected==sorted((n["net"],at) for n in after["nets"] for at in n["pins"]),"incidence")
    return sorted(changed)


def exercise(folder, source, op, args, inspect):
    folder.mkdir()
    work = folder/"working.json"
    raw = source.read_bytes()
    work.write_bytes(raw)
    before = read(work)
    after = deepcopy(before)
    try:
        edit(after,op,args)
        work.write_bytes(encode(after))
        require(after==read(work),"write failed")
        touched = changes(before,read(work),op,args)
        findings,notes = inspect(read(work))
        (folder/"variant.json").write_bytes(work.read_bytes())
    finally:
        work.write_bytes(raw)
        require(work.read_bytes()==source.read_bytes()==raw,"rollback failed")
    return dict(changed=touched,findings=sorted(findings),notes=notes,rollback=sha(work))


def run(store,dest):
    prior = store.parents[1]/"manual09/private"
    lock = read(LOCK)
    require(sha(prior/"copies.json")==lock["copies"] and documents(store/"docs")==lock["manuals"],"inputs")
    original = read(prior/"copies.json")
    require(original==private_inputs(prior),"snapshot drift")
    dest.mkdir()
    results = []
    for i,(n,op,args,expected) in enumerate(PLAN):
        root = prior/"copies"/REAL[n]
        schematic = root/"input.json"
        layout = root/"pcb.json"
        board = read(schematic)
        pcb = read(layout)
        baseline = compare_copy(board,pcb)
        require(baseline==original[REAL[n]]["layout"],"layout drift")
        before,notes = assess(board,pcb if op=="swap" else None)
        if op=="swap":
            require(baseline["state"]=="matched","no layout")
            entry = exercise(dest/str(i),layout,op,args,lambda v: assess(board,v))
        else:
            entry = exercise(dest/str(i),schematic,op,args,assess)
        post = set(entry["findings"])
        added = post-before
        entry.update(case=n,op=op,expected=expected,baseline=sorted(before),priorNotes=notes,
            added=sorted(added),lost=sorted(before-post),hit=expected in added,
            unexpected=sorted(added-{expected}))
        results.append(entry)
        print(i+1,op,entry["added"],entry["lost"])
    require(original==private_inputs(prior),"changed source")
    save(dest/"details.json",results)
    summary = dict(source=lock["copies"],code=sha(Path(__file__)),filesHash=sha(dest/"details.json"),
        copies=len(REAL),injections=sum(x["expected"] is not None for x in results),
        detected=sum(x["hit"] for x in results),controls=sum(x["expected"] is None for x in results),
        otherFindings=sum(len(x["unexpected"]) for x in results),lost=sum(len(x["lost"]) for x in results),
        restored=len(results),sourceUnchanged=True,variantManifest=manifest(dest))
    save(dest/"seal.json",summary)
    return {k:v for k,v in summary.items() if k!="variantManifest"}


def replay(store,dest):
    seal = read(dest/"seal.json")
    require({k:v for k,v in manifest(dest).items() if k!="seal.json"}==seal["variantManifest"],"variant drift")
    require(seal["code"]==sha(Path(__file__)) and seal["source"]==read(LOCK)["copies"],"copy version")
    import tempfile
    with tempfile.TemporaryDirectory(dir=store) as tmp:
        run(store,Path(tmp)/"check")
        require(read(Path(tmp)/"check"/"seal.json")==seal,"copy replay failed")
    return {k:v for k,v in seal.items() if k!="variantManifest"}


if __name__=="__main__":
    path = Path(sys.argv[1])
    print((replay if "--replay" in sys.argv else run)(path,path/"injections"))
