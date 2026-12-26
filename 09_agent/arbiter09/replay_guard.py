"""After unblinding only. Replay on the same decisions. Never modify the official ledger."""
import argparse
from collections import Counter
from pathlib import Path
from arb_inputs import read, save, sha, analyze
from arb_calls import check, obj
from arb_driver import received, chain, verify, checklock, repair_lock, final_snapshot
from arb_score import verify_report
from rated_guard import reconsider, residual


def run(root,key):
    d=root/"revised"/key
    entry=obj(d/"staged.json")
    stage=entry["new"]
    damaged=read(root/"inbox"/key)
    facts,parts,_=analyze(damaged)
    alerts=residual(facts,parts,stage["wide"])
    result=dict(prior=False,permit=False,cleared=[],review=[])
    if stage["candidate"]:
        name="audit" if entry["shared"] else "post"
        screen=entry["requests"][name]["screen"]
        raw=(d/name).read_bytes()
        check(sha(raw)==entry["requests"][name]["digest"],"review input")
        reply=received(root,key,name,raw)
        accepted,reason=chain.release(stage,chain.verdict(screen,reply))
        result=reconsider(damaged,read(d/"candidate"),stage,screen,reply,accepted,reason)
    # Do not export raw net labels.
    result["review"]=[w.split(":")[0] for w in result["review"]]
    result["inputCautions"]=len(alerts)
    return result


def summarize(rows,results):
    promoted=[r for r in rows if results[r["id"]]["permit"]]
    proper=[r for r in rows if r["truth"] and r["candidate"]["ok"]]
    good=sum(r["candidate"]["ok"] and bool(r["truth"]) for r in promoted)
    return dict(n=len(rows),faults=sum(bool(r["truth"]) for r in rows),
        cleanWithCaution=sum(not r["truth"] and bool(results[r["id"]]["inputCautions"]) for r in rows),
        eligible=len(proper),falseReject=len(proper)-good,writes=len(promoted),ok=good,
        strict=sum(r["candidate"]["strict"] for r in promoted),bad=len(promoted)-good,
        changed=sum(results[r["id"]]["permit"]!=r["final"]["written"] for r in rows),
        blocks=dict(Counter(code for r in rows for code in results[r["id"]]["review"])))


def replay(root,ledger):
    keys=verify(root)
    repair_lock(root)
    for second in (False,True):
        checklock(root,second)
    check(obj(root/"sealed.json")==final_snapshot(root),"changed decisions")
    results={k:run(root,k) for k in sorted(keys)}
    report=obj(ledger)
    verify_report(report)
    check(report["seal"]==sha((root/"sealed.json").read_bytes()),"different trial")
    rows=report["rows"]
    check(rows==obj(root/"results.json")["rows"],"public data drift")
    check(all(r["final"]["written"]==results[r["id"]]["prior"] for r in rows),"gate drift")
    main=[r for r in rows if r["group"]=="main"]
    groups=dict(main=main,residual=[r for r in rows if r["group"]=="residual"],
            triple=[r for r in main if len(r["truth"])==3])
    groups.update({k:[r for r in main if r[k]] for k in ("common","missing","templateFree")})
    return dict(phase="post hoc replay",seal=report["seal"],
        stats={k:summarize(g,results) for k,g in groups.items()},decisions=results)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for arg in ("root","ledger","output"):
        cli.add_argument(arg,type=Path)
    args=cli.parse_args()
    check(not args.output.exists() and not args.output.is_symlink(),"new file required")
    data=replay(args.root,args.ledger)
    save(args.output,data)
    print(data["stats"])
