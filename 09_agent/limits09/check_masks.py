"""Post-seal evaluation only. Compare interval support and point accuracy with original nominal ratings."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
from limit_inputs import analyze, save, sha, b
from limit_calls import check, obj
from limit_score import verify_report
from geo_rebuild import quantity


def count(flag, truth):
    out=Counter(installed=1,valid=int(flag["valid"]))
    if truth is None:
        out["unparsed"]=1
        return out
    out["known"]=1
    if not flag["valid"]:
        out["abstain"]=1
        return out
    preferred=Fraction(str(flag["estimate"]))
    lo,hi=(Fraction(str(v)) for v in flag["interval"])
    out.update(estimated=1,exact=int(preferred==truth),
               within2=int(preferred/2<=truth<=2*preferred),
               inInterval=int(lo<=truth<=hi))
    return out


def evaluate(root,report):
    verify_report(report)
    check(sha((root/"sealed.json").read_bytes())==report["seal"],"decision snapshot")
    check(report["rows"]==obj(root/"results.json")["rows"],"published rows")
    check(sha((root/"truth"/"manifest.json").read_bytes())==obj(root/"freeze.json")["seal"],"truth changed")
    info=obj(root/"truth"/"manifest.json")
    originals={}
    for name,files in info["originals"].items():
        data=b._seal_read(root/"truth"/"originals"/name,files)
        parts=analyze(data)[1]
        originals[name]={r:quantity(p["sch"],r[0]) for r,p in parts.items()}
    out=defaultdict(Counter)
    seen=set()
    for row in report["rows"]:
        origin=info["cases"][row["id"]]["origin"]
        original=originals[origin]
        clean=row["group"]=="main" and row["kind"]=="clean"
        common={s.split(":")[1] for s in row["truth"] if s.startswith("common:")}
        if clean:
            check(origin not in seen and set(row["wide"])==set(original),"clean coverage")
            seen.add(origin)
        for ref,flag in row["wide"].items():
            event=count(flag,original[ref])
            out["all"].update(event)
            if clean:
                out["unique"].update(event)
                out["unique"+ref[0]].update(event)
                out["unique"]["observedOutside"]+=flag["outside"]
                out["unique"]["flagged"]+=flag["suspect"]
            if ref in common:
                key="synchronous" if row["group"]=="main" else "residual"
                out[key].update(event)
                out[key]["observedOutside"]+=flag["outside"]
                out[key]["flagged"]+=flag["suspect"]
                for method in ("old","new"):
                    out[key][method+"Located"]+=("common:"+ref in row[method])
    check(seen==set(originals),"original board count")
    check(out["synchronous"]["installed"]==72,"synchronous count")
    return dict(seal=report["seal"],boards=len(seen),counts={k:dict(v) for k,v in out.items()})


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("ledger",type=Path)
    cli.add_argument("out",type=Path)
    args=cli.parse_args()
    stats=evaluate(args.root,obj(args.ledger))
    check(not args.out.exists() and not args.out.is_symlink(),"refuse overwrite")
    save(args.out,stats)
    print(stats["counts"])
