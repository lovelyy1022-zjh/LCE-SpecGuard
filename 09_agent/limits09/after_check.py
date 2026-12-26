"""Development replay on already graded copies. No model calls or automatic release."""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import re

import loose
from limit_inputs import analyze,read
from rated_guard import nets,rated
from joint_scan import gate,check_pair


def resistance(p):
    a=rated(p["sch"],"R")
    if (a and a==rated(p["pcb"],"R") and a[2]!="interleaved" and a[0]>0 and
        not p["ambiguous"] and all(n and ns==[n] for n,ns in p["pads"].values())):
        return float(a[0])


def mirrored(facts,parts):
    """Match external input -> resistor -> transistor base with grounded emitter on both sides."""
    ends=defaultdict(list)
    count=Counter(n for p in parts.values() for n in nets(p))
    for name,value,pins in facts["devices"]:
        bank=dict(pins)
        if set(bank)=={"B","C","E"} and bank["E"] in ("GND","0") and bank["C"]:
            ends[bank["B"]].append((name,value,bank["E"]))
    groups=defaultdict(list)
    for ref,p in parts.items():
        if p["kind"]!="R" or len(nets(p))!=2 or not (q:=resistance(p)):
            continue
        for n in nets(p):
            m=re.fullmatch(r"(.+)_(LEFT|RIGHT)",n.upper())
            other,=nets(p)-{n}
            if not m or count[other]!=1 or count[n]!=1 or len(ends[other])!=1:
                continue
            if not any(any(net==n for _,net in bank) for _,_,bank in facts["devices"]):
                continue
            groups[(m[1],ends[other][0],p["pkg"])].append((m[2],ref,q))
    for group in groups.values():
        if len(group)==2:
            (a,l,x),(b,r,y)=group
            if a!=b and max(x,y)>=10*min(x,y):
                yield l,r


def series_copy(before,parts):
    """A copied nominal from a series neighbor is ambiguous even if footprints match."""
    usage=Counter(n for p in parts.values() for n in nets(p))
    for ref in parts.keys()-before.keys():
        p=parts[ref]
        if p["kind"]!="R" or not (q:=resistance(p)):
            continue
        for other in parts.keys()&before.keys():
            t=parts[other]
            if t["kind"]!="R" or q!=resistance(t) or p["pkg"]!=t["pkg"]:
                continue
            shared=nets(p)&nets(t)
            if len(shared)==1:
                n,=shared
                if re.fullmatch(r"N\$\d+",n) and usage[n]==2:
                    yield ref


def review(before,after,wide):
    """Review original candidate. A second repair is a human-only preview."""
    facts,parts,doc=analyze(after)
    _,source,_=analyze(before)
    reasons=[]
    if loose.inspect(after):
        reasons.append("terminal gap")
    if list(series_copy(source,parts)):
        reasons.append("series nominal")
    pairs=list(mirrored(facts,parts))
    if pairs:
        reasons.append("channel asymmetry")
    if reasons!=["channel asymmetry"] or len(pairs)!=1:
        return reasons,None
    left,right=pairs[0]
    options=[]
    for target,peer in ((left,right),(right,left)):
        if any(r not in source or source[r]!=parts[r] for r in (target,peer)):
            continue
        w,z=wide.get(target,{}),wide.get(peer,{})
        if not (w.get("valid") and z.get("valid") and w.get("outside") and w.get("extreme")
                and w.get("suspect") and not z.get("outside") and not z.get("suspect")):
            continue
        q=resistance(parts[peer])
        if all(a["interval"][0]<=q<=a["interval"][1] for a in (w,z)):
            options.append({"common:"+target:parts[peer]["sch"]})
    if len(options)!=1:
        return reasons,None
    changes,=options
    new=gate.assemble(doc,changes,None)
    proof=check_pair(after,new,changes,None)
    if proof["ok"] and not review(after,new,{})[0]:
        return reasons,new
    return reasons,None


def replay(run,report):
    rows=json.loads(report.read_bytes())["rows"]
    stored={}
    for row in rows:
        k=row["id"]
        src=read(run/"inbox"/k)
        folder=run/"revised"/k/"updated"/"candidate"
        has=(folder/"board.sch").is_file()
        flags,preview=review(src,read(folder) if has else src,row["wide"])
        stored[k]=(has,flags,preview)
    # No original or injection manifest read until after proposals.
    from grade_new import assess
    results={}
    for group in ("main","residual"):
        c=Counter()
        for row in rows:
            if row["group"]!=group:
                continue
            has,flags,preview=stored[row["id"]]
            if has!=row["candidate"]["written"]:
                raise ValueError("candidate mismatch")
            if not row["truth"]:
                c["clean"]+=1
                c["cleanFlags"]+=bool(flags)
            if has:
                c["candidates"]+=1
                c["correct"]+=row["candidate"]["ok"]
                c["correctFlagged"]+=bool(flags) and row["candidate"]["ok"]
            if row["final"]["written"]:
                c["released"]+=1
                c["retained"]+=not flags
                c["wrong"]+=not row["final"]["ok"]
                c["wrongRetained"]+=not flags and not row["final"]["ok"]
                c.update(flags)
                if preview:
                    c["manualPreviews"]+=1
                    eq=assess(read(run.parent/"sources"/row["board"]),preview,row["truth"])
                    c["equivalentPreviews"]+=eq["equivalent"]
                    if len(row["truth"])==3:
                        c["triplePreviews"]+=1
                        c["equivalentTriples"]+=eq["equivalent"]
        results[group]=dict(c)
    return dict(stage="post-score development only",results=results)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for arg in ("run","report","output"):
        cli.add_argument(arg,type=Path)
    args=cli.parse_args()
    result=replay(args.run,args.report)
    with args.output.open("x",encoding="utf8") as out:
        print(json.dumps(result,indent=2,sort_keys=True),file=out)
