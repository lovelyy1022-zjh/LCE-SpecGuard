"""Generated circuits exercise prefix persistence, residual veto and exact rollback."""
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import cycle
from loop_inputs import analyze,read
from loop_score import measure
from reblind09.test_reblind_equivalence import fixture,raw
from joint_scan import gate


def paired():
    doc=fixture()
    net=doc["brd"].find(".//signal")
    net.remove(net.find("contactref"))
    doc["brd"].find(".//element[@name='R3']").set("value","220")
    return raw(doc)


def test_only_rollback_failed_branch(tmp_path):
    start=paired()
    one=gate.assemble(analyze(start)[2],{"open:C1.1":"VCC"},None)
    state,ok=cycle.advance(tmp_path,0,start,one,"open:C1.1")
    assert ok and state==one
    remaining,_,_=cycle.unresolved(state)
    assert "value:R3" in remaining and "open:C1.1" not in remaining
    bad=gate.assemble(analyze(state)[2],{"value:R3":"4.7K","common:C1":"200pF"},None)
    back,ok=cycle.advance(tmp_path,1,state,bad,"value:R3")
    assert not ok and back==state==read(tmp_path/"rollback-01")
    final=gate.assemble(analyze(back)[2],{"value:R3":"4.7K"},None)
    fixed,ok=cycle.advance(tmp_path,2,back,final,"value:R3")
    assert ok and cycle.confirmed(start,fixed,["open:C1.1","value:R3"])
    assert not cycle.confirmed(start,fixed,["open:C1.1"])
    events,problem=cycle.trace_prefix(start,fixed,["open:C1.1","value:R3"])
    assert not problem and "value:R3" in events[0]["residual"] and not events[1]["residual"]
    with pytest.raises(FileExistsError):
        gate.snapshot(tmp_path/"step-00",fixed)


def test_only_explicit_unique_mandatory_values():
    rule=dict(ref="R9",violation=True,supported=True,nominal=27)
    assert cycle.force([rule])=={"common:R9":"27"}
    assert not cycle.force([rule,dict(rule,nominal=33)])
    assert not cycle.force([dict(rule,supported=False),dict(rule,violation=False)])


def test_collateral_edit_and_stale_claim():
    src=paired()
    patch=gate.assemble(analyze(src)[2],{"open:C1.1":"VCC"},None)
    assert not cycle.confirmed(src,patch,["open:C1.1"]*2)
    assert not cycle.confirmed(src,patch,["open:C1.2"])
    assert not cycle.confirmed(src,patch,[])


def test_case_metrics_do_not_count_partial_release():
    def case(truth,sites,offered,correct,written):
        return dict(truth=truth,C=dict(sites=sites,offered=offered,correct=correct,
            written=written,ok=written and correct))
    rows=[case([],[],False,False,False),
          case(["open:R1.1","common:R2"],["open:R1.1"],True,False,True),
          case(["lost:C2"],["lost:C2"],True,True,False)]
    got=measure(rows,"C")
    assert got["accurate"]==3 and got["located"]==2 and got["locations"]==3
    assert got["falseReject"]==got["misrepair"]==1 and got["repaired"]==0
