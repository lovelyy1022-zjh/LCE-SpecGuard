"""Single paired measurement. Never read the scoring key or import the generator."""
from pathlib import Path
import sys
import time

from joint import (HERE, VERSION, StagedReview, legacy, make_card, require, read,
                   review, write, save)
from run_steps import Once
from batch import canonical, sha, manifest
from agent import write_run

BASE=HERE.parents[1]
LOCK=HERE/"freeze.json"


def old_review(raw,client):
    """Unmodified staged diagnosis per target. Suppress non-target ground and rating tasks."""
    engine=StagedReview(raw,client)
    run=engine.run
    for i,net in enumerate(sorted(engine.view.nets),1):
        card=make_card(engine.view,net)
        if legacy.classify(card) not in ("signal","bus","power"):
            continue
        t=dict(id=f"N{i}",net=net,facts=card)
        run["tools"].append(t)
        try:
            engine.diagnose(t)
        except Exception as exc:
            engine.fail(t,"net",exc)
            if isinstance(exc,OSError):
                break
    run["finalized"]=not run["failures"]
    return run


def sources():
    prev=read(HERE.parent/"steps09/freeze.json")["code"]
    require(all(sha(BASE/f)==value for f,value in prev.items()),"baseline changed")
    paths=[HERE.parent/"steps09/screen_steps.py"]
    paths.extend(HERE/file for file in ("joint.py","trial_joint.py","cases_joint.py",
                                         "freeze_joint.py","score_joint.py"))
    return {**prev,**{f.relative_to(BASE).as_posix():sha(f) for f in paths}}


def validate(stamp,store):
    require(sha(LOCK)==stamp,"wrong freeze")
    lock=read(LOCK)
    require(lock["code"]==sources() and lock["version"]==VERSION,"source drift")
    require(sha(store/"prior.json")==lock["prior"],"history drift")
    require((lock["model"],lock["digest"],lock["options"])==
            (legacy.EXPECTED_MODEL,legacy.EXPECTED_DIGEST,legacy.OPTIONS),"model drift")
    for k,b in lock["boards"].items():
        require(sha(HERE/"boards"/(k+".json"))==b["hash"],"board drift")
    return lock


ARMS={"old":(old_review,write_run),"joint":(review,write)}


def measure(store,stamp):
    lock=validate(stamp,store)
    blocked=set(read(store/"prior.json"))
    out=store/"measured"
    require(not (store/"seal.json").exists(),"already measured")
    out.mkdir()
    start=time.monotonic()
    for name,info in lock["boards"].items():
        path=HERE/"boards"/(name+".json")
        require(sha(path)==info["hash"],"input drift")
        for arm in info["order"]:
            folder=out/name/arm
            folder.mkdir(parents=True)
            print(name,arm,"start",time.strftime("%H:%M:%S"),flush=True)
            client=Once(folder,blocked,lock["budget"][arm])
            evaluate,dump=ARMS[arm]
            run=evaluate(path.read_bytes(),client)
            require(run["readOnly"] and not run["executed"] and not run.get("proposals"),"write")
            dump(folder,run)
            print(name,arm,"calls",len(run["requests"]),"failures",len(run["failures"]),flush=True)
    validate(stamp,store)
    save(store/"seal.json",dict(freeze=stamp,seconds=time.monotonic()-start,files=manifest(out)))
    print("seal",sha(store/"seal.json"),flush=True)


if __name__=="__main__":
    measure(Path(sys.argv[1]),sys.argv[2])
