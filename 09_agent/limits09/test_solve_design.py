from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import solve_design as design
from reblind09.test_reblind_equivalence import fixture,raw


def leg(x,y):
    return dict(kind="R",sch="10K",pcb="10K",pkg="0603",library="",
                ambiguous=False,pads={"1":(x,[x]),"2":(y,[y])})


def test_resolve_divider():
    parts={"R1":leg("3V3","tap"),"R2":leg("tap","GND")}
    facts={"devices":[]}
    result=design.interval(facts,parts,"R1",{"tapRangeV":[1.60,1.70]})
    assert result["min"]<10000<result["max"]
    parts["R1"].update(sch="1M",pcb="1M")
    assert design.interval(facts,parts,"R1",{"tapRangeV":[1.60,1.70]})==result


def test_inspection_keeps_original():
    src=raw(fixture())
    before=dict(src)
    result=design.inspect(src,{})
    assert result["requiresHumanApproval"] and src==before
    assert result["additionalChecks"]["copiedSeries"]==[]
    assert design.inspect(src,{},src)["additionalChecks"]==result["additionalChecks"]
    with pytest.raises(ValueError):
        design.inspect(src,{"R999":{"bandHz":[10,30]}})


@pytest.mark.parametrize("bad",[{"bandHz":[30,10]},{"tapRangeV":[1,True]},{"requiredHoldS":-1},
                               {"bogus":10},{"bandHz":[100,200]}])
def test_reject_bad_requirements(bad):
    with pytest.raises(ValueError):
        design.interval({"devices":[]},{"R1":leg("3V3","GND")},"R1",bad)
