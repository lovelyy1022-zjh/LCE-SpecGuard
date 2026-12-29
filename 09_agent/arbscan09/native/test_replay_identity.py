"""Offline protocol tests, including ambiguous identities and transport corruption."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from replay_capture import bridge
from replay_identity import check_ids,bind
from replay_worker import lock


def sample():
    row=dict(designator="R3",uniqueId="r3")
    frame=dict(attrs=[row],sch=dict(components=[dict(row,primitiveId="s3")],
               netlist=dict(rows=[dict(row,pinNumber="1"),dict(row,pinNumber="2")])),
               pcb=dict(components=[dict(designator="R3",primitiveId="p3")]))
    return frame


class TestReplay(unittest.TestCase):
    def test_identity(self):
        self.assertEqual(bind(sample(),[]),{})
        for value in ("zz","gge3","UNIQUER3","gge2",None):
            state=sample()
            state["attrs"][0]["uniqueId"]=value
            with self.assertRaises(ValueError):
                check_ids(state,{},warm=True)

    def test_blank_cannot_move(self):
        state=sample()
        state["attrs"][0]["uniqueId"]="UNIQUER3"
        with self.assertRaises(ValueError):
            check_ids(state,{"R3"},warm=False)

    def test_netlist_must_agree(self):
        for mode in ("schematic","pad"):
            state=sample()
            if mode=="pad":
                state["sch"]["netlist"]["rows"][0]["uniqueId"]="r4"
            else:
                state["sch"]["components"][0]["uniqueId"]="r5"
            with self.assertRaises(ValueError):
                bind(state,[])

    def test_duplicate(self):
        state=sample()
        state["pcb"]["components"].append(deepcopy(state["pcb"]["components"][0]))
        with self.assertRaises(ValueError):
            bind(state,[])

    def test_transport(self):
        def emulated(name,value,split=False):
            payload=json.dumps(dict(component=value))
            return bridge(lambda *a:dict(payload=payload,size=len(payload)+int(split)),name,"")
        self.assertEqual(emulated("header","插针 10 kΩ")["component"],"插针 10 kΩ")
        for value,split in [("\ufffd",False),("插针",True)]:
            with self.assertRaises(ValueError):
                emulated("header",value,split)

    def test_receipt(self):
        data=json.loads((HERE/"summary.json").read_bytes())
        self.assertFalse(data["release"])
        self.assertEqual(data["files"],lock())
        for trial in data["attempts"]:
            self.assertTrue(trial["independentlyEquivalent"])
            self.assertEqual(trial["exact"],trial["sites"])
            self.assertEqual(trial["checks"][0],trial["checks"][2])
            self.assertIn("netlist-id",trial["negative"])
            self.assertIn("unselected-value",trial["negative"])
            if trial["source"]=="fresh4":
                self.assertIn("persisted-alias",trial["negative"])


if __name__=="__main__":
    unittest.main()
