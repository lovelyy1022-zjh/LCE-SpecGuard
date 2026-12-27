"""Only first/ask/post/review send data. No grading until all arms are sealed."""
import argparse
from pathlib import Path
from branch_inputs import check_inputs,check,obj,save,sha,digest,HERE
from limit_calls import jobs,send
import limit_driver as base
from run_pair import snapshots


def stamp(root,create=False):
    names=sorted([p.name for p in HERE.glob("*.py") if not p.name.startswith(("test_","view_","recount","publish_"))]+["policy.md"])
    locked=dict(files={f:digest(HERE/f) for f in names},
                freeze=sha((root/"freeze.json").read_bytes()))
    path=root/"rules.json"
    if create and not path.exists():
        save(path,locked)
    check(obj(path)==locked,"changed repair rule")
    return locked


def state(root):
    return snapshots(root,["loops","loop-receipts","loop-verdicts","loop-physics"])


def confirm(root):
    record=obj(root/"locked.json")
    check(record==dict(code=stamp(root),cases=state(root),base=sha((root/"sealed.json").read_bytes())),
          "extended seal mismatch")
    check(obj(root/"sealed.json")==base.final_snapshot(root),"prior stages changed")


def main(root,phase,cap):
    check_inputs(root)
    if phase not in ("first","ask","post","review"):
        check(not cap,"offline step")
    if phase=="first":
        send(root,jobs(root),"first",cap)
    elif phase in ("plan","rebuild"):
        base.operate(root,phase=="rebuild")
    elif phase in ("ask","post"):
        from call_pool import dispatch
        dispatch(root,phase=="post",cap)
    elif phase=="seal":
        base.seal(root)
    elif phase=="lock":
        print(stamp(root,True))
    else:
        stamp(root)
        if phase=="grade":
            confirm(root)
            from branch_score import grade
            grade(root)
            confirm(root)
            return
        import branch_run
        if phase=="prepare":
            branch_run.prepare(root)
        elif phase=="review":
            branch_run.send_new(root,cap)
        elif phase=="finish":
            branch_run.finish(root)
            save(root/"locked.json",dict(code=stamp(root),cases=state(root),
                 base=sha((root/"sealed.json").read_bytes())))
            confirm(root)
            print("sealed",sha((root/"locked.json").read_bytes()))
    check_inputs(root)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("phase",choices="first plan ask rebuild post seal lock prepare review finish grade".split())
    p.add_argument("root",type=Path)
    p.add_argument("--cap",type=int,default=0)
    args=p.parse_args()
    main(args.root,args.phase,args.cap)
