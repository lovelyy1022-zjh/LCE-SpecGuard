"""Offline controls. No editor, private snapshots, HTTP or writes are needed."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from native_release import HERE,OUT,directory,isolated,native,pair_samples,seal
from native_value import project
from loop_gate import same_readback
from pair_policy import authorize,partition


def sample():
    target=dict(designator="R1",uniqueId="u1",value="0.1K")
    rows=[dict(target,pinNumber=str(i),net=net) for i,net in enumerate(("X","Y"),1)]
    other=dict(designator="C1",uniqueId="u2",value="10p")
    pads=[dict(padNumber=r["pinNumber"],net=r["net"]) for r in rows]
    clean=dict(totalCount=0,violations=[])
    return dict(
        sch=dict(components=[dict(target,otherProperty={"Value":"0.1K"}),deepcopy(other)],
                 netlist=dict(rows=rows,nets={}),wires=[],netFlags=[],netLabels=[]),
        attrs=[target,other],sc=[],pours=[],
        pcb=dict(components=[dict(designator="R1",pads=pads)],counts=dict(arcs=0),
                 pads=deepcopy(pads),netNames=["X","Y"],vias=[],outline=[],lines=[]),
        erc=clean,drc=dict(detailed=deepcopy(clean)))


class NativeChecks(unittest.TestCase):
    def test_scope(self):
        prior=native.OUT
        cases=pair_samples.CASES.copy()
        with self.assertRaises(ValueError):
            with isolated():
                self.assertEqual(directory("c1_power").parent,OUT)
                directory("../escape")
        self.assertEqual(native.OUT,prior)
        self.assertEqual(pair_samples.CASES,cases)

    def test_keyboard_resources(self):
        with isolated():
            actions=[dict(a,new=a["old"],old=a["new"]) for a in pair_samples.defects("keyboard")]
        ready,held=partition(actions,[])
        self.assertEqual(list(map(len,ready)),[1,2])
        plan=dict(ready=ready,held=held)
        key=seal(plan)
        self.assertEqual(authorize(plan,ready[0],key),"allowed")
        self.assertEqual(authorize(plan,ready[1][:1],key),"dependent")
        self.assertEqual(authorize(plan,ready[0]*2,key),"overlap")
        self.assertEqual(authorize(plan,ready[0],""),"stale")
        self.assertEqual(authorize(plan,[dict(actions[0],new="GND")],key),"foreign")

    def test_reversible_projection(self):
        trial=sample()
        after=project(trial,"R1","0.1K","1K")
        self.assertEqual(trial,sample())
        self.assertEqual(after["attrs"][0]["value"],"1K")
        self.assertEqual([r["value"] for r in after["sch"]["netlist"]["rows"]],["1K","1K"])
        self.assertEqual(project(after,"R1","1K","0.1K"),trial)

    def test_refuse_stale_or_unbound(self):
        for mutate in (
                lambda x:x["attrs"][0].update(value="100K"),
                lambda x:x["attrs"][0].update(uniqueId="wrong"),
                lambda x:x["sch"]["netlist"]["rows"][0].update(pinNumber="2"),
                lambda x:x["pcb"]["components"][0]["pads"][0].update(net="Y"),
                lambda x:x["attrs"].append(deepcopy(x["attrs"][0]))):
            trial=sample()
            mutate(trial)
            with self.assertRaises(ValueError):
                project(trial,"R1","0.1K","1K")

    def test_cold_read_deviations(self):
        expected=project(sample(),"R1","0.1K","1K")
        self.assertFalse(same_readback(expected,deepcopy(expected)))
        for mutate in (
                lambda x:x["attrs"][0].update(value="0.1K"),
                lambda x:x["sch"]["netlist"]["rows"][1].update(value="0.1K"),
                lambda x:x["attrs"][1].update(value="11p"),
                lambda x:x["pcb"]["pads"][1].update(net="X"),
                lambda x:x["drc"]["detailed"].update(totalCount=1)):
            observed=deepcopy(expected)
            mutate(observed)
            with self.assertRaises(ValueError):
                same_readback(expected,observed)

    def test_published_counts(self):
        data=json.loads((HERE/"summary.json").read_bytes())
        self.assertFalse(data["release"] or data["blind"])
        count=data["reusedPublicDesigns"]
        self.assertEqual(len(set(data["sha256"].values())),count)
        for digest in data["sha256"].values():
            self.assertRegex(digest,r"^[0-9a-f]{64}$")
        row=data["topology"]
        self.assertEqual((row["exact"],row["accepted"],row["sites"]),(3,3,3))
        self.assertEqual((row["controlProposals"],row["extra"],row["residual"]),(0,0,0))
        self.assertEqual(row["baseline"],row["final"])
        self.assertTrue(row["unselectedStable"])
        self.assertEqual([s["retained"] for s in row["steps"]],[1,1,3])
        self.assertEqual([s["residual"] for s in row["steps"]],[2,2,0])
        first,rejected,last=row["steps"]
        self.assertTrue(rejected["rollback"])
        self.assertEqual(rejected["trialResidual"],1)
        self.assertEqual(rejected["active"],first["active"])
        self.assertEqual(last["active"],row["final"])
        self.assertEqual(data["completedSessions"]["topology"],9)
        values=data["knownNominal"]
        self.assertEqual(len(values),count-1)
        self.assertEqual(data["completedSessions"]["knownNominal"],4*len(values))
        for item in values:
            self.assertEqual(item["instances"],1)
            self.assertEqual(item["reopened"],2)
            self.assertEqual(item["steps"],[item["before"]]*4)
            readings=item["ohms"]
            self.assertEqual(readings["original"],readings["reopenedRestoration"])
            self.assertEqual(readings["reopenedFault"],1000)
            self.assertEqual(readings["original"],{"f10_1":100,"f10_0":10000}[item["source"]])
            for flag in ("restored","schematic","board","unselectedStable"):
                self.assertTrue(item[flag])
            self.assertFalse(item["release"])


if __name__=="__main__":
    unittest.main()
