import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import field_facts
from postcheck import measured, release_holds


def network(kind="C"):
    def part(kind,v,x,y):
        return dict(kind=kind,sch=v,pcb=v,pads={"1":(x,[x]),"2":(y,[y])})
    ref = kind+"2"
    return {"R1":part("R","10K","3V3","out"), ref:part(kind,"100nF" if kind=="C" else "20K","out","GND")}, [
        dict(refs=["R1"],role="series",unit="ohm",min=9000,max=11000),
        dict(refs=[ref],role="filtering" if kind=="C" else "divider",unit="pF" if kind=="C" else "ohm",
            min=90000 if kind=="C" else 19000,max=110000 if kind=="C" else 21000)]


def test_network_calculation():
    for kind,val in (("C","1/1000"),("R","11/5")):
        parts,rules = network(kind)
        pair, = measured(parts,rules)
        assert pair["actual"] == val and pair["within"] is True
        rules[1]["max"] *= 2
        rules[1]["min"] = rules[1]["max"]-10
        assert measured(parts,rules)[0]["within"] is False
        parts["R1"]["pads"]["1"]=("3V3",[])
        assert not measured(parts,rules)


def test_fail_closed():
    parts,rules = network()
    answer = {"rules":rules,"function":"RC"}
    facts = {"geometry":"ok","vacancies":[]}
    rows = field_facts.verify_constraints(parts,rules)
    assert not release_holds(facts,rows,answer)
    assert release_holds(facts,rows,answer,changes=["value:R1"])
    assert not release_holds(facts,rows,answer,trusted_schematic=True,changes=["value:R1"])
    assert release_holds(facts,rows,None)
    assert release_holds(dict(facts,vacancies=["?"]),rows,answer)
    rows["C2"]["state"]="unknown"
    assert release_holds(facts,rows,answer)
