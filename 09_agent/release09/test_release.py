"""Fault-independent checks on the escalation and acceptance paths."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import release_inputs
import order_release as rules
import release_run as run
from analysis_cache import read_only_job
from test_order_controls import attach,items,raw,schematic,translator,solve


def repeated(count=4, discord=False, one_network=False):
    rows={}
    for i in range(count):
        val="22k" if not i else ("12k" if i==1 and discord else "10k")
        rows["R"+str(i+1)]=(val,"","VCC","NET"+str(i if not one_network else 0))
    doc=schematic(rows,[])
    for r in rows:
        attach(items(doc,r)[1],"RES0603Y100X","vendor")
    return raw(doc)


def test_masked_peers_and_readback(tmp_path):
    data=repeated()
    proof,cards,output=solve(data,tmp_path)
    assert proof["R1"]["q"]==10000 and cards["R1"]["controls"]==3
    state,edits,steps,fresh=output[:4]
    assert steps[0]["accepted"] and edits==["common:R1"]
    assert not fresh["R1"]["conflict"] and fresh["R1"]["unique"]
    assert run.joint_release.verified(data,state,edits)


@pytest.mark.parametrize("kwargs",[dict(count=3),dict(discord=True),dict(one_network=True)])
def test_weak_controls_abstain(kwargs):
    data=repeated(**kwargs)
    _,evidence=rules.establish(data,{"wide":{},"trials":[]},[])
    assert "R1" not in evidence


def test_uncorroborated_alert_is_advisory():
    items=[dict(site="common:R1",reason="extreme masked discrepancy",block=True),
           dict(site="common:R2",reason="small polarized capacitor needs review",block=True),
           dict(site="common:R3",reason="high impedance reset link",block=True)]
    hard,advice=rules.triage({"alerts":items},{"common:R2"})
    assert advice==["common:R1"] and hard["alerts"]==items[1:] and len(items)==3


def test_only_weak_reason_is_removed():
    scan=dict(alerts=[dict(site="common:R1",reason="extreme masked discrepancy",block=True)])
    a=dict(plan=dict(claims=["common:R1"],edits=[],barriers=["extreme masked discrepancy","terminal gap"]),
           scan=scan,finalScan=scan)
    b=rules.recalibrate(a,dict(plan=dict(claims=[]),finalScan=dict(alerts=[])))
    assert b["plan"]["barriers"]==["terminal gap"] and b["plan"]["claims"]==[]
    assert len(a["plan"]["barriers"])==2


def test_cache_is_scoped_and_guards_against_mutation():
    state=raw(translator())
    before=release_inputs.analyze
    with pytest.raises(RuntimeError,match="mutation"):
        with read_only_job():
            data=release_inputs.analyze(state)
            assert release_inputs.analyze(state) is data
            data[1]["R1"]["sch"]="altered"
    assert release_inputs.analyze is before
    assert before(state)[1]["R1"]["sch"]!="altered"


def test_incomplete_proposal_is_never_promoted():
    a,why,_=run.inspect_joint(None,None,dict(plan=dict(proposal=True,
       barriers=["partial transaction remains"]),arbitration=[]),None)
    assert not a and why==["partial transaction remains"]
