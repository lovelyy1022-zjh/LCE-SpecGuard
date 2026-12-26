"""Offline counterexamples. No editor or archive required."""
from pathlib import Path
import sys
import unittest
from copy import deepcopy

sys.path.insert(0,str(Path(__file__).resolve().parent))
from role_grade import masked,nets,gaps
from role_report import totals
from plane_review import oriented,supports
from test_operating_editor import example
from visible import decide


class RoleNativeTests(unittest.TestCase):
    def test_all_connectors_missing(self):
        state=dict(sch=dict(components=[{"designator":"J3"}]),attrs=[],sc=[],
                   pcb=dict(components=[dict(designator="J3",primitiveId="q",padCount=6),
                                        dict(designator="J5",primitiveId="z",padCount=1)],
                            pads=[dict(primitiveId="q"+str(i),componentId="q") for i in range(6)]
                                  +[dict(primitiveId="z0",componentId="z")]))
        original=deepcopy(state)
        out=masked(state,{"J3"})
        self.assertEqual([p["primitiveId"] for p in out["pcb"]["pads"]],["z0"])
        self.assertEqual(state,original)
        state["pcb"]["pads"].pop(0)
        with self.assertRaises(ValueError):
            masked(state,{"J3"})

    def test_hidden_pin_cannot_excuse_wrong_neighbor_net(self):
        x=dict(sch=dict(netlist=dict(nets={"ground":[dict(designator="C3",pinNumber="1")],
              "signal":[dict(designator="R8",pinNumber="2"),dict(designator="C3",pinNumber="2")]})))
        expected={"signal":[dict(designator="R8",pinNumber="2")]}
        self.assertEqual(nets(x,{"C3"}),expected)
        x["sch"]["netlist"]["nets"]["signal"][0]["pinNumber"]="1"
        self.assertNotEqual(nets(x,{"C3"}),expected)

    def test_numbering_is_not_authority_to_write(self):
        v=example()
        v["templates"]=[]
        self.assertEqual(gaps(v),["R13"])
        self.assertEqual(decide(v)["actions"],[])
        self.assertEqual(list(supports(v)),[])

    def test_role_requires_supply_and_ground(self):
        v=example()
        v["templates"][0]["nets"]=["mid","VDD"]
        v["wires"][0]["net"]="GND"
        v["tracks"]=[dict(net="mid",a=[40,40],b=[140,40])]
        v["padViaCenters"]=[[40,40]]
        item,=supports(v)
        self.assertEqual(item["ground"],"GND")
        self.assertEqual(item["ref"],"R13")
        v["templates"][0]["nets"]=["mid","unknown"]
        self.assertEqual(list(supports(v)),[])

    def test_one_branch_cannot_count_as_complete(self):
        cases=[dict(groupResolved=False,unexpectedProposals=0,
                    faults=[dict(remainingPeers=2,verified=True),
                            dict(remainingPeers=0,verified=False)])]
        stats=totals(cases)
        self.assertEqual((stats["groups"],stats["complete"],stats["verified"]),(1,0,1))
        self.assertEqual((stats["noPeer"],stats["noPeerVerified"]),(1,0))

    def test_direction_requires_single_unoccupied_orthogonal_end(self):
        v=example()
        t=v["templates"][0]
        v["tracks"]=[dict(net="mid",a=[40,40],b=[140,40])]
        v["padViaCenters"]=[[40,40]]
        p,q,_=next(oriented(v,"mid",t,1))
        self.assertEqual((p,q),((140,40),(260,40)))
        v["tracks"].append(dict(net="mid",a=[140,40],b=[40,40]))
        self.assertEqual(list(oriented(v,"mid",t,1)),[])
        v["tracks"].pop()
        v["tracks"][0]["b"]=[150,60]
        self.assertEqual(list(oriented(v,"mid",t,1)),[])


if __name__=="__main__":
    unittest.main()
