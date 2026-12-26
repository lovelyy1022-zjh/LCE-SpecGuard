"""Offline adjudication. This code may see ground truth. The actuator may not."""
import argparse
from copy import deepcopy
import json

from limit_fixture import HERE,EXAMPLES,load,limits,directory,read_copy,need,sha
from limit_public import source,manifest
from limit_run import origin,decision
from limit_gate import inspect,active,check_pair,dangling_review
from arb_gate import arbitration,inspect as physical
from arb_journal import read,seal,STAGES
from dual_grade import own,tagged,protect,same_fault,qualify,checks
from role_grade import masked,nets,absent
from rescan_review import assess_input


def transient_ids(saved,opened):
    """Explain advisory differences. Never used to authorize a write or accept a repair."""
    data=deepcopy(saved)
    affected=[]
    on_sheet={c["designator"] for c in opened["sch"]["components"]+opened["sch"]["netlist"]["rows"]}
    for attr in data["attrs"]:
        ref=attr["designator"]
        if ref and ref not in on_sheet and attr.get("uniqueId")=="UNIQUE"+ref:
            if tagged(opened["attrs"],ref).get("uniqueId")=="":
                affected.append(ref)
                attr["uniqueId"]=""
    return data,affected


def public_input(job,f):
    row=load(job/"injection.json")
    original=row["original"]
    opened=load(job/"confirmed.json")
    need(sha(source(f["case"]))==f["original"],"changed upstream")
    need(f["sessionsClosed"] and f["input"]==load(job/"input.json"),"wrong input")
    for k in ("input","confirmed"):
        read_copy(job,f[k])
    saved,transient=transient_ids(row["missing"],opened)
    same_fault(saved,opened)
    pin=f.get("pinOnly",False)
    lost=row["refs"]
    need(len(lost)==int(not pin) and not row["wrong"],"unsupported operation")
    if pin:
        op=row["open"]
        expected=deepcopy(original)
        board=expected["pcb"]
        part=tagged(board["components"],op["ref"])
        for pads,empty in ((part["pads"],None),(own(board,part),"")):
            pad,=[p for p in pads if str(p["padNumber"])==op["pin"]]
            need(op["old"] and op["old"]==pad["net"] and not op["new"],"invalid detach")
            pad["net"]=empty
    else:
        expected=masked(original,set(lost))
        need(not row["open"] and absent(opened,lost[0]),"omission failed")
    protect(expected,opened,set())
    need(nets(opened)==nets(original,set(lost)),"other circuits changed")
    return original,opened,pin,len(transient)


def inputs(job):
    f=load(job/"fixture.json")
    case=f["case"]
    temporary=0
    injection=load(job/"injection.json")
    peers=package=None
    if case in EXAMPLES:
        before,state,old,row=assess_input(job)
        peers,package=row["templatePeers"],row["samePackage"]
        pin=False
        lost=EXAMPLES[case][1]
        prior=row["exactSites"]
        distinct="sample"+str(row["index"])
    else:
        before,state,pin,temporary=public_input(job,f)
        lost=None if pin else injection["refs"][0]
        prior=None
        distinct=case
    report=inspect(state,pin)
    missing=report["missing"]
    exact=(missing["review"] and missing["hints"]==[lost]) if lost else None
    def inverse(key,items):
        op=injection[key]
        if not op:
            return None
        targets=report[items]
        return len(targets)==1 and targets[0]["ref"]==op["ref"] and (
            key!="open" or targets[0]["pin"]==op["pin"]) and (
            targets[0]["old"]==op["new"] and targets[0]["new"]==op["old"])
    wrong=inverse("wrong","wrong")
    wire=inverse("open","opens")
    grade=(exact,wrong,wire)
    control=inspect(before,pin)
    row=dict(case=case,design=distinct,pinOnly=pin,transientIds=temporary,normalAlert=active(control),
             totalSites=sum(g is not None for g in grade),exactSites=grade.count(True),
             oldExact=prior,missingAlert=missing["review"] if lost else None,
             missingExact=exact,nominalExact=wrong,pinExact=wire,
             components=len(before["pcb"]["components"]),
             pads=len(before["pcb"]["pads"]),tracks=len(before["pcb"]["lines"]),
             checksBefore=checks(before),checksDamaged=checks(state),
             sheets=injection.get("layout",{}).get("sheets",1))
    if lost:
        row["postHocDangling"]=[dangling_review(s) for s in (before,state)]
        if case in EXAMPLES:
            row.update(templatePeers=peers,samePackage=package)
    return before,state,report,row,lost


def verify(job,include_incomplete=False):
    before,state,plan,row,lost=inputs(job)
    pin=row["pinOnly"]
    bound,data,_=origin(job,pin)
    if include_incomplete and not (job/"result.json").exists():
        if (job/"bound.json").exists():
            need(bound==load(job/"bound.json"),"changed input")
        # A frozen input is useful for detection, never evidence of repair or rollback.
        row.update(status="incomplete",gate=decision(plan),restarted=False,recovered=False,
                   rollback=False)
        return row
    need(bound==load(job/"bound.json") and bound["proposal"]==plan,"changed input")
    result=load(job/"result.json")
    status=result["status"]
    reason=decision(plan)
    need(not result["release"] and reason==result["reason"],"gate drift")
    row.update(status=status,gate=reason,restarted=False,recovered=False,rollback=False)
    stages=[k for k in STAGES if (job/(k+".json")).exists()]
    if status=="held":
        need(not stages and reason!="eligible" and not (job/"rollback.json").exists(),
             "unexpected edit")
        return row
    need(status in ("candidate","restored") and stages==result["steps"]==list(STAGES[:len(stages)]),
         "order drift")
    tip=seal(bound)
    material={}
    for stage in stages:
        mark,s,updated=read(job,stage,tip)
        need(mark["source"]==sha(data),"bad ancestry")
        tip=seal(mark)
        data=updated
        material[stage]=s
        if stage=="correct":
            if status=="restored" and stages==["correct"] and row["transientIds"] and pin:
                live,transient=transient_ids(s["after"],state)
                need(len(transient)==row["transientIds"] and not (job/"restart.json").exists(),
                     "unexplained rejection")
                check_pair(state,live,plan,pin)
                same_fault(before,live)
                row["veto"]="unselected temporary identifiers"
            else:
                check_pair(state,s["after"],plan,pin)
                need(load(job/"restart.json")==dict(exit=75,tip=tip),"missing stop")
    need(tip==result["tip"],"wrong recovery tip")
    if status=="restored":
        mark,restored,_=read(job,"rollback",seal(bound))
        need(mark["source"]==bound["digest"] and inspect(restored,pin)==plan,"wrong rollback")
        same_fault(state,restored)
        row["rollback"]=True
        if row.get("veto"):
            return row
    reopened=material["reopen"]["state"]
    same_fault(material["correct"]["after"],reopened)
    follow=check_pair(state,reopened,plan,pin)
    row.update(restarted=True,remainingAlert=active(follow),checksReopened=checks(reopened))
    if lost:
        protect(masked(before,{lost}),reopened,set())
        need(absent(reopened,lost) and nets(reopened)==nets(before,{lost}),"unverified residual")
    if status=="restored":
        need(result["probe"] and active(follow) and reason=="unexplained omission"
             and len(stages)==2,"unexpected rejection")
        return row
    need(not result["probe"] and reason=="eligible" and not (job/"rollback.json").exists(),
         "unexpected acceptance")
    if pin:
        need(len(stages)==2 and not active(follow),"incomplete pin")
        same_fault(before,reopened)
        final=reopened
    else:
        act,=arbitration(reopened,material["reopen"]["physical"])["actions"]
        need([act]==plan["actions"] and act["ref"]==lost,"wrong reconstruction")
        built=material["build"]
        poured=material["repour"]
        need(not built.get("failure") and built["created"]==built["placed"]==[lost]
             and poured["fills"]>0 and not poured.get("failure"),"incomplete action")
        final=material["final"]["state"]
        physical(reopened,material["reopen"]["physical"],act,final,material["final"]["physical"])
        protect(before,final,{lost})
        qualify(before,final,{lost})
        need(not active(inspect(final)),"unresolved fault")
    row.update(recovered=True,checksFinal=checks(final))
    return row


def count(rows):
    controls={}
    for r in rows:
        need(controls.setdefault(r["design"],r["normalAlert"])==r["normalAlert"],"control drift")
    return dict(projects=len(controls),normalAlerts=sum(controls.values()),reopened=len(rows),
                localizedCases=sum(r["exactSites"]==r["totalSites"] for r in rows),
                incomplete=sum(r["status"]=="incomplete" for r in rows),
                exactSites=sum(r["exactSites"] for r in rows),sites=sum(r["totalSites"] for r in rows),
                recovered=sum(r["recovered"] for r in rows),restarted=sum(r["restarted"] for r in rows),
                rollback=sum(r["rollback"] for r in rows),held=sum(r["status"]=="held" for r in rows))


def summarize(rows):
    need(len({r["case"] for r in rows})==len(rows),"duplicate case")
    public=[r for r in rows if r["design"] in manifest()]
    triples=[r for r in rows if r["totalSites"]==3]
    return dict(scope="local development",release=False,cases=rows,total=count(rows),
                public=count(public),triples=count(triples),
                pinOnly=count([r for r in rows if r["pinOnly"]]),
                withOmission=count([r for r in rows if r["missingExact"] is not None]),
                previousTripleSites=sum(r["oldExact"] for r in triples))


def review(names,include_incomplete=False):
    return summarize([verify(directory(n),include_incomplete) for n in names])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("jobs",nargs="+")
    parser.add_argument("--verify-summary",action="store_true")
    parser.add_argument("--include-incomplete",action="store_true")
    a=parser.parse_args()
    with limits():
        report=review(a.jobs,a.include_incomplete)
        if a.verify_summary:
            need(json.loads(json.dumps(report))==json.loads((HERE/"summary.json").read_bytes()),
                 "published counts changed")
            print("verified native snapshots, checkpoints and independent comparison")
        else:
            print(json.dumps(report,indent=2))
