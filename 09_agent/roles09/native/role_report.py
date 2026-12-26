"""Offline aggregate. Count the post-hoc extension once and label its separate denominator."""
import argparse
import json
from role_grade import check_trial
from role_fixture import directory,load,need
from dual_grade import checks


def totals(trials):
    parts=[p for t in trials for p in t["faults"]]
    unique=[p for p in parts if not p["remainingPeers"]]
    return dict(groups=len(trials),complete=sum(t["groupResolved"] for t in trials),
                faults=len(parts),verified=sum(p["verified"] for p in parts),
                noPeer=len(unique),noPeerVerified=sum(p["verified"] for p in unique),
                otherProposals=sum(t["unexpectedProposals"] for t in trials))


def summary(ground,paired,fpc,posthoc=True):
    jobs=[directory(k) for k in (ground,paired,fpc)]
    need(len(set(jobs))==3,"duplicate input")
    info=[load(j/"fixture.json") for j in jobs]
    need(info[0]["original"]==info[1]["original"]!=info[2]["original"],"sample identities")
    need(len({c["input"]["sha"] for c in info})==3,"same file reused")
    cases=[check_trial(j) for j in jobs]
    need(cases[1]["recoveryConfirmed"],"missing recovery proof")
    res=dict(phase="developmentReplay",reusedProjects=2,newHoldoutProjects=0,
             firstPass=totals(cases),cases=dict(zip(("ground","pair","connector"),cases)),
             checkpointDRC=checks(load(jobs[1]/"candidate/created.json")["after"])[0],
             releaseReady=False)
    if posthoc:
        from plane_contact import verify_contact
        from plane_review import check
        trial=check_trial(jobs[0],alternate=True)
        proof=verify_contact(jobs[0])
        path=jobs[0]/"extension/contact.json"
        if path.exists():
            need(proof==load(path),"physical receipt")
        need(proof["passed"] or not any(p["verified"] for p in trial["faults"]),
             "unsupported return contact")
        res["postHocGround"]=dict(evidence=check(jobs[0]),trial=trial,contact=proof,
                                  checkpointDRC=checks(load(jobs[0]/"extension/created.json")["after"])[0])
        res["sameThreeCasesWithExtension"]=totals([trial,*cases[1:]])
    return res


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("ground")
    p.add_argument("paired")
    p.add_argument("connector")
    p.add_argument("--initial",action="store_true")
    a=p.parse_args()
    print(json.dumps(summary(a.ground,a.paired,a.connector,not a.initial),indent=2,allow_nan=False))
