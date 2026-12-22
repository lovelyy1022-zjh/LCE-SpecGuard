"""Strict and functional recovery denominators are kept separate."""
from pathlib import Path
import sys
from trial_board import MODEL, validate, manifest, load, sha, canonical, need, decode, question, scan, pack
from board_scan import verify
from fixtures_board import oracle


def row(k,expected,detected,selected,after_pass,truth_nets):
    targets = set(expected)
    wanted = set(truth_nets)
    changes = set(selected)
    alerts = set(detected)
    faulty = bool(targets)
    functional = faulty and bool(changes) and after_pass and alerts==wanted
    return dict(case=k,truth=sorted(targets),selected=sorted(changes),faulty=faulty,
        detected=bool(alerts),branches=len(wanted),hits=len(alerts&wanted),extra=len(alerts-wanted),
        positionHits=len(changes&targets),functional=functional,strict=functional and changes==targets,
        cleanEdited=not faulty and bool(changes))


def aggregate(rows):
    return dict(n=len(rows),correct=sum(r["faulty"]==r["detected"] for r in rows),
        positives=sum(r["faulty"] for r in rows),positiveHits=sum(r["faulty"] and r["detected"] for r in rows),
        falseAlerts=sum(r["detected"] and not r["faulty"] for r in rows),
        **{k:sum(x[k] for x in rows) for k in
           ("branches","hits","extra","positionHits","functional","strict","cleanEdited")})


def score(store,stamp):
    cfg = validate(store,stamp)
    out = store/"measured"
    seal = load(store/"seal.json")
    need(seal["freeze"]==stamp and seal["files"]==manifest(out),"broken seal")
    keys = load(store/"key.json")
    need(canonical(keys)==cfg["labels"] and set(keys)==set(cfg["tasks"]),"labels")
    rows = []
    for k,y in keys.items():
        board = load(store/"inputs"/(k+".json"))
        report = load(out/k/"review.json")
        need(report==scan(board) and not report["uncovered"],"replay mismatch")
        after = load(out/k/"board.json")
        selected = report.get("selected",{})
        if selected:
            verify(board,after,selected)
        else:
            need(board==after,"unselected edits")
        targets = oracle(board,y)
        r = row(k,y["faults"],report["failed"],selected,not oracle(after,y),targets)
        log = load(out/k/"response.json")
        need(log["request"]==question(board),"prompt drift")
        answer = decode(MODEL,log["request"],log["reply"]).get("state","invalid")
        r.update(action=report["action"],model=answer,seconds=log["seconds"],
                 parts=len(board["parts"]),checks=len(board["checks"]),feasible=report.get("feasible",0))
        rows.append(r)
    need(len(rows)==30 and sum(x["faulty"] for x in rows)==20,"scope")
    return dict(seal=sha(store/"seal.json"),freeze=stamp,runtime=load(out/"runtime.json"),
        engine=aggregate(rows),parts=sum(x["parts"] for x in rows),checks=sum(x["checks"] for x in rows),
        groups={str(n):aggregate([x for x in rows if x["branches"]==n]) for n in range(3)},
        model=dict(name=MODEL,correct=sum(x["model"]==("故障" if x["faulty"] else "合格") for x in rows),
           hits=sum(x["faulty"] and x["model"]=="故障" for x in rows),
           falseAlerts=sum(not x["faulty"] and x["model"]=="故障" for x in rows),
           pending=sum(x["model"] not in ("故障","合格") for x in rows),
           seconds=round(sum(x["seconds"] for x in rows),3))),rows


if __name__=="__main__":
    print(pack(score(Path(sys.argv[1]),sys.argv[2])[0]).decode())
