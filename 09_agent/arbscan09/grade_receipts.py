"""Score actual reviews. Keep the original grader and all three sealed arms immutable."""
import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from batch_flow import HERE,stamp,check_inputs,check,confirm,save,obj,digest

PIN="9678ce2771e506f938bbaf5a59e85129a5923c150db98d62c40fce4d965af78a"
BEFORE='        proposed=stage["proposal"]'
AFTER='        proposed=bool(stage["proposal"] and not stage["barriers"])'


def rule(root,register=False):
    path=root/"receipt-rule.json"
    base=HERE/"bench_score.py"
    check(stamp(root)["files"]["bench_score.py"]==digest(base)==PIN,"unexpected grader")
    expected=dict(original=PIN,change=[BEFORE,AFTER],implementation=digest(Path(__file__)))
    if register:
        check(not (root/"locked.json").exists() and not path.exists(),"register before unsealing")
        save(path,expected)
    check(obj(path)==expected,"receipt counting rule changed")
    return expected


def count(root,final):
    pending={k:0 for k in "ABC"}
    entries=list((root/"loops").glob("*/case.json"))
    if final:
        check(len(entries)==len(check_inputs(root)["jobs"]),"cohort incomplete")
    for p in entries:
        case=obj(p)
        for k in "ABC":
            plan=case[k]["plan"]
            submitted=bool(plan["proposal"] and not plan["barriers"])
            check(submitted==(k in case["mapping"]),"review assignment differs")
            if final:
                vote=obj(root/"loop-verdicts"/(p.parent.name+".json"))[k]
                check(vote["reviewed"]==submitted and (submitted or not vote["accepted"]),"receipt drift")
            pending[k]+=int(plan["proposal"] and not submitted)
    return len(entries),pending


def grade(root):
    confirm(root)
    rule(root)
    print("blocked before submission",count(root,True),flush=True)
    # One checked substitution in a temporary module. Spawned graders inherit this import directory.
    text=(HERE/"bench_score.py").read_text(encoding="utf8")
    check(text.count(BEFORE)==1,"unexpected number of grading sites")
    with TemporaryDirectory(dir=root.parent) as temp:
        path=Path(temp)/"submitted_score.py"
        path.write_text(text.replace(BEFORE,AFTER),encoding="utf8",newline="\n")
        sys.path.insert(0,temp)
        try:
            import submitted_score
            check(Path(submitted_score.__file__).resolve()==path.resolve(),"wrong grader module")
            submitted_score.grade(root)
        finally:
            sys.path.remove(temp)
            sys.modules.pop("submitted_score",None)
    rule(root)
    confirm(root)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",choices=["register","grade"])
    parser.add_argument("root",type=Path)
    args=parser.parse_args()
    if args.phase=="register":
        print(rule(args.root,True))
    else:
        grade(args.root)
