"""Synthetic unit tests. These never start the editor or inspect local trial data."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from dual_plan import infer, own
from dual_grade import protect


def challenge():
    record = dict(ref="C43",part="known-part",value="22nF",footprint="TH-100",nets={"1":"A","2":"B"})
    part = dict(designator="C42",componentName=record["part"],footprint="TH-100",value="22nF",
                x=10,y=0,rotation=0,mirror=False,pins=[dict(x=0,y=0,pinNumber="1"),dict(x=20,y=0,pinNumber="2")])
    sch=dict(components=[part],netlist=dict(rows=[]),netFlags=[],netLabels=[],
             wires=[dict(net="A",line=[0,150,100,150]),dict(net="B",line=[120,150,200,150])])
    pcb=dict(components=[dict(designator="C42",primitiveId="e30",x=100,y=0,rotation=0,
                              layer=1,footprint="TH-100")],netNames=["A","B"],outline={},counts=dict(arcs=0),
             vias=[],pads=[dict(primitiveId="e30e1",x=50,y=0,padNumber="1",layer=12),
                           dict(primitiveId="e30e2",x=150,y=0,padNumber="2",layer=12)],
             lines=[dict(net="A",startX=50,startY=0,endX=50,endY=300),
                    dict(net="A",startX=50,startY=300,endX=20,endY=380),
                    dict(net="A",startX=50,startY=300,endX=50,endY=450),
                    dict(net="B",startX=150,startY=0,endX=150,endY=300)])
    return [record],dict(sch=sch,pcb=pcb,attrs=[],sc=[],pours=[])


class InverseEditorTests(unittest.TestCase):
    def test_branch_and_bend_without_coordinates(self):
        assembly,state=challenge()
        result,=infer(assembly,state)
        self.assertEqual(result["schematic"],[110,150,0])
        self.assertEqual(result["pcb"],[100,300,0])
        self.assertEqual(result["peer"],"C42")

    def test_missing_peer_conflicting_nets_or_two_sites(self):
        for flag in ("peer","net","second","single","partial"):
            assembly,state=challenge()
            if flag=="peer":
                assembly[0]["value"]="1nF"
            elif flag=="net":
                assembly[0]["nets"]["2"]="A"
            elif flag=="second":
                state["pcb"]["lines"].append(dict(net="B",startX=150,startY=300,endX=150,endY=450))
            elif flag=="single":
                state["pcb"]["components"].append(dict(designator="C43",primitiveId="e31"))
            else:
                state["sch"]["wires"].pop()
            with self.assertRaises(ValueError,msg=flag):
                infer(assembly,state)

    def test_protect_unselected_lines_and_devices(self):
        _,state=challenge()
        protect(state,deepcopy(state),set())
        for field in ("lines","components","pads"):
            changed=deepcopy(state)
            changed["pcb"][field][0]["x"]=310
            with self.assertRaises(ValueError):
                protect(state,changed,set())

    def test_concatenated_pad_ids(self):
        _,state=challenge()
        board=state["pcb"]
        short=dict(primitiveId="e3",designator="R7")
        board["components"].append(short)
        self.assertFalse(own(board,short))
        self.assertEqual(len(own(board,board["components"][0])),2)


if __name__=="__main__":
    unittest.main()
