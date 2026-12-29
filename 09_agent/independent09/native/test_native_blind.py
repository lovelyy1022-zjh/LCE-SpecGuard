"""Offline controls. Never open a live project or a network connection."""
import copy
import json
from pathlib import Path
import sys
import unittest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from choose_nodes import choose
from native_receipt import manifest
from native_audit import validate
from native_bom_scan import parse,scan,parts
from native_bom_trial import lock


def circuit():
    rows=[]
    attrs=[]
    components=[]
    for n in range(1,6):
        ref=f"R{n}"
        attrs.append(dict(designator=ref,uniqueId=ref))
        pins=[]
        for number,net in [(1,"signal" if n<=3 else "power"),(2,"reference")]:
            rows.append(dict(designator=ref,uniqueId=ref,pinNumber=number,net=net))
            pins.append(dict(padNumber=number,net=net))
        components.append(dict(designator=ref,pads=pins))
    return dict(locked=[],state=dict(attrs=attrs,sch=dict(netlist=dict(rows=rows)),
                pcb=dict(netNames=["signal","power","reference"],components=components)))


class TrialTests(unittest.TestCase):
    def test_deterministic_shared_pair(self):
        desc=circuit()
        out=choose(desc,"id")
        desc["state"]["pcb"]["components"].reverse()
        self.assertEqual(out,choose(desc,"id"))
        self.assertEqual(len(set(x[0] for x in out)),3)
        self.assertEqual(out[0][2],out[1][2])
        self.assertNotEqual(out[0][2],out[2][2])
        self.assertEqual(len({out[0][2],out[0][3],out[2][2]}),3)

    def test_no_locked_edits(self):
        board=circuit()
        board["locked"]=["R1","R2","R3"]
        with self.assertRaises(ValueError):
            choose(board,"id")

    def test_duplicate_or_missing_identity(self):
        scenario=circuit()
        scenario["state"]["attrs"]*=2
        with self.assertRaises(ValueError):
            choose(scenario,"id")

    def test_published_replay(self):
        receipt=json.loads((HERE/"summary.json").read_bytes())
        self.assertTrue(validate(receipt))
        for wrong in ("unselectedStable","release"):
            damaged=copy.deepcopy(receipt)
            damaged["cases"][0][wrong]=not damaged["cases"][0][wrong]
            with self.assertRaises(ValueError):
                validate(damaged)
        receipt["cases"][0]["attempts"][0]["vetoed"]=False
        with self.assertRaises(ValueError):
            validate(receipt)

    def test_sources_unique(self):
        self.assertEqual(len({v["repo"].split("/")[0] for v in manifest().values()}),4)


HEADER=("Supplier\tSupplier Part\tManufacturer\tManufacturer Part\tValue\tFootprint\t"
        "Designator\tQuantity\n")
ROW="LCSC\tC1\tM\tABC\t1kΩ\tR0603\tR2\t1\n"


class AssemblyTests(unittest.TestCase):
    def test_conflict(self):
        for data in [ROW+ROW,ROW+ROW.replace("R2","R3").replace("ABC","DEF"),
                     ROW.replace("R2","R2,R3")]:
            with self.assertRaises(ValueError):
                parse(HEADER+data)
        with self.assertRaises(ValueError):
            parts(ROW.encode("utf-16"))

    def test_unauthorized_values(self):
        state=circuit()["state"]
        state["attrs"]=[dict(designator="R2",uniqueId="R2",value="2kΩ",footprint=dict(name="R0603"))]
        state["sch"]["components"]=[dict(designator="R2",uniqueId="R2",value="2kΩ",
            componentName="ABC",symbolName="ABC",footprint="R0603",otherProperty=dict(Value="2kΩ"))]
        for row in state["sch"]["netlist"]["rows"]:
            row["value"]="2kΩ"
        catalog=parse(HEADER+ROW)
        self.assertEqual(scan(state,catalog)["ops"],[dict(ref="R2",old="2kΩ",new="1kΩ")])
        for change in [dict(mpn="DEF"),dict(package="R0402"),dict(value="4uF")]:
            with self.assertRaises(ValueError):
                scan(state,{"R2":dict(catalog["R2"],**change)})
        state["attrs"][0]["value"]="1kΩ"
        with self.assertRaises(ValueError):
            scan(state,catalog)

    def test_vendor_summary(self):
        doc=json.loads((HERE/"bom_summary.json").read_bytes())
        self.assertEqual(doc["lock"],lock())
        self.assertEqual(doc["checks"][0],doc["checks"][-1])
        self.assertEqual(doc["sites"],doc["exact"])
        self.assertEqual(doc["covered"],11)
        self.assertFalse(doc["complete"] or doc["release"])
        self.assertTrue(doc["unselectedStable"] and doc["independentlyColdVerified"])
        self.assertEqual(doc["restored"],2)
        self.assertEqual(doc["residual"],0)


if __name__=="__main__":
    unittest.main()
