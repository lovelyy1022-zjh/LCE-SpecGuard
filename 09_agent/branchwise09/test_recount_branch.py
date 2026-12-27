"""Finite synthetic ledger. No report, project files, API, or implementation imports."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import recount_branch as rc


def arm(truth, state="none"):
    success=state=="good"
    written=state in ("good","bad")
    offered=written or state=="denied"
    correct=success or state=="denied"
    found=bool(truth) and state!="none"
    values=int(any(s.startswith("common:") for s in truth) and correct)
    return dict(sites=list(truth) if found else [],strict=False,preview=state!="none",
                previewOK=correct or state=="partial",offered=offered,correct=correct,
                written=written,ok=success,commonPreview=values,commonWritten=values if written else 0)


def summary(batch,k):
    # Independent per-group formula. Empty groups deliberately retain zeros.
    alerts=[r for r in batch if r[k]["sites"]]
    faults=[r for r in batch if r["truth"]]
    n, F=len(batch),len(faults)
    bad=sum(not r["truth"] for r in alerts)
    labels=[s.partition(":")[0] for r in batch for s in r["truth"]]
    detected=[s.partition(":")[0] for r in alerts for s in r["truth"]]
    total=lambda key:sum(r[k][key] for r in batch)
    return dict(cases=n,normal=n-F,faults=F,accurate=n-F-bad+len(alerts)-bad,detected=len(alerts)-bad,
                fp=bad,locations=len(labels),reported=len(detected),located=len(detected),
                completeLocation=len(alerts)-bad,offered=total("offered"),correct=total("correct"),
                written=total("written"),repaired=total("ok"),misrepair=total("written")-total("ok"),
                normalWrites=0,falseReject=total("correct")-total("ok"),
                types={t:[detected.count(t),n] for t,n in Counter(labels).items()})


def fixture():
    rows=[]
    plan=("clean notation order lost lost lost lost value common common open open-open common-value "
          "common-open lost-open lost-value lost-value-open lost-common-open lost-value-open lost-common-open "
          "clean common lost open").split()
    for i in range(12):
        for j,kind in enumerate(plan):
            idx=j-2 if 3<=j<=6 else j-15 if 16<=j<=19 else 1
            tokens={"lost":"lost:R"+str(idx),"open":"open:C9.2","common":"common:C7","value":"value:R8"}
            truth=[] if kind in ("clean","order","notation") else [tokens[t] for t in kind.split("-")]
            if kind=="open-open":
                truth[1]="open:R2.1"
            missing=kind.startswith("lost")
            free=missing and idx==1
            through=missing and idx==2
            a=arm(truth,{3:"bad",5:"bad",6:"denied",8:"good",23:"good"}.get(j,"none"))
            b=deepcopy(a)
            if j==4:
                b["sites"]=list(truth)
            guards=["untouched"] if j in (4,5,8) else []
            if guards:
                b.update(written=False,ok=False,commonWritten=0)
            c=deepcopy(b)
            if j==3:
                c=arm(truth,"good")
            if j==4:
                c=arm(truth,"partial")
            same=j not in (3,4) and c["preview"]
            veto=["cf check"] if j==5 else []
            scan=dict(scanned=4,alerts=[dict(site=truth[0],reason="untouched",block=True)] if guards else [])
            arbitration=[dict(site=truth[0],reason="model",cleared=j==3)] if j in (3,8) else []
            cf=(dict(usable=2,passives=3,skipped=1,measured=1,scenarios=6,weak=1,inferred=[],
                     balanced=[],veto=veto) if c["preview"] else None)
            rows.append(dict(id=f"{i}-{j}",board=f"b{i}",truth=truth,kind=kind,
                             group="main" if j<20 else "residual",templateFree=free,noPeer=free,
                             through=through,freeThrough=False,nonRepeatThrough=False,
                             commonFault="common" in kind,A=a,B=b,C=c,guards=guards,barriers=veto,cf=cf,
                             scan=scan,arbitration=arbitration,shared={},sameCandidate=same,
                             probe=list(truth) if j==23 else [],preview=c["preview"],previewOK=c["previewOK"],
                             usage={"first":dict(prompt=100,cached=10,write=10,completion=30,reasoning=20)},
                             bill="0.00048600"))
    rows[0]["usage"]["masked"]=dict(rows[0]["usage"]["first"])
    rows[0]["bill"]="0.00097200"
    rows[1]["shared"]["masked"]=rows[0]["id"]
    groups=rc.split(rows)
    summaries={n:{k:summary(g,k) for k in "ABC"} for n,g in groups.items()}
    fees=dict(calls=288,prompt=28800,cached=2880,write=2880,completion=8640,reasoning=5760,
              usd="0.13996800")
    stages={"first":dict(fees),"masked":dict(calls=1,usd="0.00048600",**rows[0]["usage"]["masked"])}
    fees=dict(calls=289,prompt=28900,cached=2890,write=2890,completion=8670,reasoning=5780,
              usd="0.14045400")
    return dict(rows=rows,summary=summaries,fees=fees,stages=stages,
                model="gpt-6.2-sol",effort="medium",
                rates={"input":"2","output":"10","cached":"0.10","write30m":"2.50"})


class Recount(unittest.TestCase):
    def test_valid(self):
        doc=fixture()
        stats=rc.check(doc)
        json.dumps(stats,allow_nan=False)
        self.assertEqual(stats["AtoC"],{"corrected":12,"stoppedWrong":12,"lostCorrect":12})
        self.assertEqual(stats["BtoC"],{"corrected":12})
        self.assertEqual(stats["AtoB"],{"stoppedWrong":12,"lostCorrect":12})
        self.assertEqual(stats["counterfactual"]["vetoed"],12)
        self.assertEqual(stats["branchAudit"]["stopped"],24)
        self.assertEqual(stats["branchAudit"]["releasedAfterReview"],12)
        self.assertEqual(stats["strata"]["newCandidate"]["C"]["previewOK"],24)
        self.assertEqual(stats["strata"]["sameCandidate"]["B"]["previewOK"],24)
        self.assertEqual(stats["sharedReferences"],1)
        self.assertEqual(stats["logicalCalls"],290)
        self.assertEqual(stats["allPaidCalls"],289)
        self.assertEqual(stats["independentSites"],12)
        self.assertEqual(stats["sitesRecovered"],12)
        self.assertEqual(stats["strata"]["missing"]["independentSites"],48)
        self.assertEqual(stats["strata"]["freeThrough"]["A"]["cases"],0)
        self.assertEqual(stats["strata"]["commonFault"]["A"]["commonWritten"],12)
        self.assertEqual(stats["strata"]["commonFault"]["C"]["commonWritten"],0)
        self.assertEqual(stats["strata"]["main"]["C"]["previewLoss"],36)
        self.assertEqual(stats["usd"],"0.14045400")
        self.assertIsNone(stats["strata"]["freeThrough"]["A"]["rates"]["location"])
        self.assertEqual(stats["strata"]["main"]["paired"]["wholeCase"]["gained"],12)
        self.assertEqual(stats["strata"]["residual"]["C"]["residualDetected"],12)
        doc["rows"][3]["cf"]["response"]={"C1":[[1,1,1,1],[2,2,2,2]]}
        self.assertEqual(rc.check(doc),stats)

    def test_reject_ledger_drift(self):
        for key,mutation in {
            "receipt":lambda d,r:d["stages"]["first"].update(usd="0.1399"),
            "cache":lambda d,r:r[0]["usage"]["first"].update(cached=-1),
            "cost":lambda d,r:r[0].update(bill="0.00000000"),
            "veto":lambda d,r:r[5].update(guards=[]),
            "changedPreview":lambda d,r:r[3]["B"].update(strict=True),
            "sameCandidate":lambda d,r:r[3].update(sameCandidate=True),
            "sharedDuplicateBilling":lambda d,r:r[0].update(shared={"masked":"0-0"}),
            "sharedOwner":lambda d,r:r[1].update(shared={"masked":"0-4"}),
            "sharedCycle":lambda d,r:r[1].update(shared={"masked":"0-1"}),
            "unknownOwner":lambda d,r:r[1].update(shared={"masked":"not-a-case"}),
            "arbUnresolved":lambda d,r:r[3]["arbitration"][0].update(cleared=False),
            "directBarrier":lambda d,r:r[3].update(barriers=["hold"]),
            "wrongAlertType":lambda d,r:r[5]["scan"]["alerts"][0].update(block=1),
            "hiddenGuard":lambda d,r:r[5]["scan"]["alerts"][0].update(block=False),
            "missingClaim":lambda d,r:r[4]["B"].update(sites=[]),
            "unreviewedVeto":lambda d,r:r[3]["cf"].update(veto=["unreviewed"]),
            "negativeScanned":lambda d,r:r[3]["scan"].update(scanned=-1),
            "probe":lambda d,r:r[23].update(probe=["open:R3.1"]),
            "common":lambda d,r:r[8]["C"].update(commonWritten=1),
            "duplicated":lambda d,r:r[0].update(id=r[1]["id"]),
            "missingSite":lambda d,r:r[16]["truth"].__setitem__(0,"lost:R33"),
            "classification":lambda d,r:r[3].update(templateFree=False),
            "stratum":lambda d,r:r[3].update(freeThrough=True),
            "counterfactual":lambda d,r:r[8]["cf"].update(scenarios=3),
            "partial":lambda d,r:r[4]["C"].update(ok=True),
            "published":lambda d,r:d["summary"]["freeThrough"]["C"].update(accurate=12),
        }.items():
            with self.subTest(key=key):
                report=fixture()
                mutation(report,report["rows"])
                with self.assertRaises(ValueError):
                    rc.check(report)


if __name__=="__main__":
    unittest.main()
