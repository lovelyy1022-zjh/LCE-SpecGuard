"""One private measurement, no key access. Explicitly separate repeated engineering copies."""
import sys
from pathlib import Path
import time
from manual import HERE, VERSION, read, save, require, legacy, joint, review, write, verify_originals
from batch import canonical, sha, manifest
from run_steps import Once
from copycheck import compare_copy

BASE=HERE.parents[1]
LOCK=HERE/"freeze.json"
ARMS={"guarded":(joint.review,joint.write),"manual":(review,write)}
REAL=("case1_clean_mcu","case2_injected","case3_555_breathing")


def sources():
    paths=set(read(HERE.parent/"joint09/freeze.json")["code"])
    paths.update(str(p.relative_to(BASE).as_posix()) for p in [
        HERE/n for n in ("trial_manual.py","manual.py","catalog09.py","boards09.py",
                          "freeze_manual.py","score_manual.py","copycheck.py")])
    return {k:sha(BASE/k) for k in sorted(paths)}


def private_inputs(store):
    result={}
    for name in REAL:
        folder=store/"copies"/name
        original=read(folder/"snapshot.json")
        require(original==read(folder/"sch1.json")==read(folder/"sch2.json"),"unstable copy")
        projected=read(folder/"input.json")
        require(projected==dict(schemaVersion=1,components=[
            {k:c.get(k) for k in ("designator","name","footprint","value","pins")}
            for c in original["components"]],nets=[dict(net=n["net"],pins=n["pins"]) for n in original["nets"]]),
            "snapshot projection")
        pcb=read(folder/"pcb.json")
        result[name]=dict(files=manifest(folder),layout=compare_copy(original,pcb))
    return result


def validate(store,stamp):
    require(sha(LOCK)==stamp,"wrong freeze")
    lock=read(LOCK)
    require(lock["version"]==VERSION and lock["code"]==sources(),"code drift")
    require(lock["model"]==legacy.EXPECTED_MODEL and lock["digest"]==legacy.EXPECTED_DIGEST and
            lock["options"]==legacy.OPTIONS,"model drift")
    require(sha(store/"prior.json")==lock["prior"],"history drift")
    require(lock["manuals"]==verify_originals(store/"manuals"),"original drift")
    require(sha(store/"copies.json")==lock["copies"] and
            read(store/"copies.json")==private_inputs(store),"copy drift")
    for k,meta in lock["boards"].items():
        require(sha(HERE/"boards"/(k+".json"))==meta["hash"],"board drift")
    return lock


def schedule(lock,store):
    for k,meta in lock["boards"].items():
        for arm in meta["order"]:
            yield k,arm,HERE/"boards"/(k+".json"),lock["budget"][arm]
    for k in REAL:
        yield k,"manual",store/"copies"/k/"input.json",lock["budget"]["copy"]


def measure(store,stamp):
    lock=validate(store,stamp)
    blocked=set(read(store/"prior.json"))
    out=store/"measured"
    require(not (store/"seal.json").exists(),"already sealed")
    out.mkdir()
    start=time.monotonic()
    for k,arm,path,limit in schedule(lock,store):
        folder=out/k/arm
        folder.mkdir(parents=True)
        print(k,arm,"start",time.strftime("%H:%M:%S"),flush=True)
        require(sha(path)==(read(store/"copies.json")[k]["files"]["input.json"] if k in REAL
                          else lock["boards"][k]["hash"]),"input drift")
        client=Once(folder,blocked,limit)
        engine,dump=ARMS[arm]
        run=engine(path.read_bytes(),client)
        require(run["readOnly"] and not run["executed"],"write")
        dump(folder,run)
        print(k,arm,"calls",len(run["requests"]),"failures",len(run["failures"]),flush=True)
    validate(store,stamp)
    save(store/"seal.json",dict(freeze=stamp,seconds=time.monotonic()-start,files=manifest(out)))
    print("seal",sha(store/"seal.json"),flush=True)


if __name__=="__main__":
    measure(Path(sys.argv[1]),sys.argv[2])
