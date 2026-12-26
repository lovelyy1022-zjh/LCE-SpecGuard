"""Synthetic circuit variants only. The editor and fixture archive are not opened."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from present_only import solve
from visible import decide,project


def template(ref,nets,value):
    return dict(ref=ref,family=ref[0],part="generic-"+value,value=value,
                layer=2,footprint="symmetric",numbers=["1","2"],nets=nets,
                symbol=dict(offsets=[[10,0],[-10,0]],rotation=0),
                land=dict(offsets=[[0,-60],[0,60]],rotation=0))


def example(is_cap=False):
    left,common=("+3.3V","mid") if not is_cap else ("other","feedback")
    refs=["R12","R14","R15"]
    peers=[template("R14",[common,"GND"],"22k")]
    if is_cap:
        refs=["C19","C21","R60"]
        peers=[template("C21",["neighbor",common],"330pF"),
               template("R60",["neighbor",left],"15k")]
    return dict(symbols=refs,footprints=list(refs),pins=[],templates=peers,
                occupied=[[120,20],[190,20]],padViaCenters=[[250,260],[250,140],[210,150]],
                wires=[dict(line=[120,20,150,20],net=left),dict(line=[170,20,190,20],net=common)],
                tracks=[dict(net=left,a=[250,260],b=[400,260]),
                        dict(net=common,a=[250,140],b=[400,140]),
                        dict(net=common,a=[400,140],b=[210,150])])


class PresentOnlyTests(unittest.TestCase):
    def test_divider_and_copper_branch(self):
        view=example()
        result=decide(view)
        self.assertEqual(result,solve(view))
        item,=result["actions"]
        self.assertEqual((item["ref"],item["value"]),("R13","22k"))
        self.assertEqual(item["nets"],{"1":"+3.3V","2":"mid"})
        self.assertEqual(item["schematic"],[160,20,180])
        self.assertEqual(item["pcb"],[400,200,180])
        view["templates"][0]["value"]="6.8k"
        self.assertEqual(solve(view)["actions"][0]["value"],"6.8k")

    def test_linked_capacitors_require_bridge(self):
        view=example(True)
        item,=solve(view)["actions"]
        self.assertEqual(item["ref"],"C20")
        self.assertEqual(item["value"],"330pF")
        self.assertEqual(item["evidence"]["bridge"],"R60")
        view["templates"].pop()
        self.assertEqual(solve(view)["actions"],[])

    def test_two_distinct_branches_and_partial_detection(self):
        a=example()
        b=example(True)
        # The capacitor branch has a different location and independent nodes.
        for wire in b["wires"]:
            for i in (0,2):
                wire["line"][i]+=500
        for track in b["tracks"]:
            track["a"][0]+=500
            track["b"][0]+=500
        for pos in b["occupied"]+b["padViaCenters"]:
            pos[0]+=500
        b["templates"][1]["ref"]="R12"
        b["symbols"].remove("R60")
        b["footprints"].remove("R60")
        combined={k:a[k]+b[k] for k in a}
        actions=decide(combined)["actions"]
        self.assertEqual([p["ref"] for p in actions],["C20","R13"])
        first,remaining=actions
        combined["symbols"].append(first["ref"])
        combined["footprints"].append(first["ref"])
        combined["occupied"].extend(first["evidence"]["schematic"])
        combined["padViaCenters"].extend(first["evidence"]["pcb"])
        self.assertEqual(decide(combined)["actions"],[remaining])

    def test_incomplete_or_nonunique_support(self):
        for variant in ("wrong_pin_pitch","conflicting_endpoint","two_bridges","no_network"):
            view=example(True)
            if variant=="wrong_pin_pitch":
                view["templates"][0]["land"]["offsets"][0][1]-=4
            elif variant=="conflicting_endpoint":
                view["pins"].append([120,20,"unexpected"])
            elif variant=="two_bridges":
                view["templates"].append(template("R61",["neighbor","other"],"22k"))
            else:
                view["wires"][0]["net"]=None
            self.assertFalse(solve(view)["actions"],variant)

    def test_abstain_without_unique_support(self):
        for variant in ("many_gaps","no_hole","single_side","ties","no_terminal","no_copper","no_rail"):
            v=example()
            if variant=="many_gaps":
                v["symbols"].append("R17")
                v["footprints"].append("R17")
            elif variant=="no_hole":
                v["symbols"].append("R13")
                v["footprints"].append("R13")
            elif variant=="single_side":
                v["symbols"].append("R13")
            elif variant=="ties":
                v["templates"].append(template("R15",["mid","GND"],"100k"))
            elif variant=="no_terminal":
                v["occupied"].append([150,20])
            elif variant=="no_copper":
                v["padViaCenters"].append([400,140])
            else:
                v["templates"][0]["nets"][1]="signal"
            self.assertFalse(solve(v)["actions"],variant)

    def test_prohibited_context_is_not_used(self):
        view=example()
        with self.assertRaises(ValueError):
            solve(dict(view,bom=["not input"]))
        live=dict(sch=dict(components=[],netFlags=[],netlist=dict(rows=[]),wires=[]),
                  pcb=dict(components=[],pads=[],vias=[],lines=[]))
        original=project(live)
        live.update(receipt="ignored",targets=["ignored"],drc="ignored",archive="ignored")
        live["sch"]["netlist"]["historical"]="ignored"
        self.assertEqual(project(live),original)
        self.assertEqual(solve(original)["status"],"no_action")

    def test_renaming_and_translation(self):
        v=deepcopy(example())
        v["symbols"]=["R501","R503","R504"]
        v["footprints"]=list(v["symbols"])
        v["templates"][0]["ref"]="R503"
        for t in v["tracks"]:
            t["a"][0]+=230
            t["b"][0]+=230
        for p in v["padViaCenters"]:
            p[0]+=230
        act,=solve(v)["actions"]
        self.assertEqual((act["ref"],act["pcb"]),("R502",[630,200,180]))


if __name__=="__main__":
    unittest.main()
