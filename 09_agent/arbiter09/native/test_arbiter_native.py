"""Synthetic receipt and dissent checks. No CLI sessions or API calls."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from arb_fixture import native_jobs,fixture,native,directory,EXAMPLES
from arb_gate import seal
from arb_journal import check_marker,read
from arb_probe import alter
from arb_appeal import examine
from arb_slots import holes,alternatives
import arb_journal


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.mark=dict(stage="correct",directory="correct-abcdef123456",closed=True,parent="root",
                       job="fixture",snapshot=seal({"state":"ok"}),copy=dict(sha="unchanged"))

    def test_marker_owner_and_parent(self):
        check_marker(self.mark,"correct","root","fixture")
        for args in [("build","root","fixture"),("correct","none","fixture"),
                     ("correct","root","other")]:
            with self.assertRaises(ValueError):
                check_marker(self.mark,*args)

    def test_reject_invalid_markers_before_open(self):
        with native_jobs():
            job=directory("fixture")
            with patch.object(arb_journal,"load") as access:
                for invalid in ("directory","parent","closed"):
                    with self.assertRaises(ValueError):
                        read(job,"correct","root",alter(self.mark,invalid))
                access.assert_not_called()

    def test_detect_changed_evidence_before_native_read(self):
        with native_jobs():
            job=directory("fixture")
            with patch.object(arb_journal,"load",return_value={"state":"changed"}), \
                 patch.object(arb_journal,"read_copy") as read_file:
                with self.assertRaises(ValueError):
                    read(job,"correct","root",self.mark)
                read_file.assert_not_called()

    def test_copy_verification(self):
        original=deepcopy(self.mark)
        bad=alter(self.mark,"copy")
        self.assertEqual(self.mark,original)
        self.assertNotEqual(self.mark["copy"],bad["copy"])
        with native_jobs():
            with patch.object(arb_journal,"load",return_value={"state":"ok"}), \
                 patch.object(arb_journal,"read_copy",side_effect=ValueError("hash failed")) as check:
                with self.assertRaises(ValueError):
                    read(directory("fixture"),"correct","root",bad)
                self.assertEqual(check.call_args.args[1],bad["copy"])

    def test_scope_restored_on_error(self):
        previous=native.OUT
        known=deepcopy(fixture.CASES)
        with self.assertRaises(ValueError):
            with native_jobs():
                self.assertTrue(set(EXAMPLES)<=set(fixture.CASES))
                directory("../other")
        self.assertEqual(native.OUT,previous)
        self.assertEqual(fixture.CASES,known)

    def test_non_numeric_evidence_rejected(self):
        self.assertEqual(seal({"v":1,"x":2}),seal({"x":2,"v":1}))
        with self.assertRaises(ValueError):
            seal({"v":float("nan")})


def passive():
    ref="R3"
    return dict(sch=dict(components=[dict(designator=ref,footprint="TH",
          pins=[{},{}],componentName="MFR0W4F1003A50",value="1k",uniqueId="linked",
          otherProperty={"Description":"阻值:100k;精度:±1%;","LCSC Part Name":"100k ±1%"})],
          netlist=dict(rows=[dict(designator=ref,pinNumber="1",net="GND"),
                             dict(designator=ref,pinNumber="2",net="out")])),
          pcb=dict(components=[dict(designator=ref,footprint="TH",primitiveId="e37")],
                   pads=[dict(primitiveId="e37e1",padNumber="1",net="GND"),
                         dict(primitiveId="e37e2",padNumber="2",net="")]),
          attrs=[dict(designator=ref,value="1k",uniqueId="linked")])


class ObjectionTests(unittest.TestCase):
    def test_pin_objection_has_to_specify_pad(self):
        state=passive()
        self.assertEqual(examine(state,"open","R3","2")["decision"],"supported")
        self.assertEqual(examine(state,"open","R3","1")["decision"],"refuted")
        self.assertEqual(examine(state,"open","R3")["decision"],"unknown")
        state["pcb"]["pads"][1]["net"]="other"
        self.assertEqual(examine(state,"open","R3","2")["decision"],"unknown")

    def test_metadata_and_device_code(self):
        state=passive()
        self.assertEqual(examine(state,"value","R3")["decision"],"supported")
        state["attrs"][0]["value"]="100k"
        self.assertEqual(examine(state,"value","R3")["decision"],"unknown")
        state["sch"]["components"][0]["value"]="0.1M"
        self.assertEqual(examine(state,"value","R3")["decision"],"refuted")

    def test_duplicate_symbol_and_link_mismatch(self):
        state=passive()
        state["attrs"][0]["uniqueId"]="other"
        self.assertEqual(examine(state,"value","R3")["decision"],"unknown")
        state["sch"]["components"]*=2
        self.assertEqual(examine(state,"missing","R3")["decision"],"unknown")

    def test_missing_is_not_inferred_from_a_typo(self):
        self.assertEqual(examine(passive(),"missing","R245")["decision"],"unknown")


class GeometryTests(unittest.TestCase):
    def setUp(self):
        # No symbol library or installed component field is provided.
        self.view=dict(occupied=[],pins=[[0,0,"a"],[60,0,"b"]],padViaCenters=[[1,2],[101,2]],
                       wires=[dict(net="a",line=[0,0,10,0]),dict(net="b",line=[50,0,60,0])],
                       tracks=[dict(net="a",a=[1,2],b=[11,2]),dict(net="b",a=[91,2],b=[101,2])])

    def test_two_domain_centers_without_library(self):
        slot,=holes(self.view)
        self.assertEqual(slot["sch"],(30,0))
        self.assertEqual(slot["pcb"],(51,2))
        self.assertEqual(slot["nets"],("a","b"))

    def test_reject_branch_or_wrong_net(self):
        self.view["tracks"].append(dict(net="a",a=[11,2],b=[11,30]))
        self.assertEqual(holes(self.view),[])
        self.view["tracks"].pop()
        self.view["tracks"][0]["net"]="c"
        self.assertEqual(holes(self.view),[])

    def test_same_pitch_different_parts(self):
        slot,=holes(self.view)
        rows=[dict(footprint=k,value=v,land=dict(offsets=[[-40,0],[40,0]]),
                   symbol=dict(offsets=[[0,20],[0,-20]]))
              for k,v in [("F1","1k"),("F2","10k"),("F1","2k")]]
        self.assertEqual(alternatives(slot,dict(templates=rows)),dict(footprints=2,markings=3))


if __name__=="__main__":
    unittest.main()
