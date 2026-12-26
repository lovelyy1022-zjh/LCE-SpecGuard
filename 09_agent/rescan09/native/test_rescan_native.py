"""Dry offline contracts. These tests never start the editor."""
from decimal import Decimal
import json
from pathlib import Path
import unittest

from rescan_solver import designation, missing, mismatch, nominal, scan


class NativeSignals(unittest.TestCase):
    def setUp(self):
        self.view=dict(symbols=["C1","C3"],footprints=["C1","C3"],pins=[],
            occupied=[],tracks=[],padViaCenters=[],
            wires=[dict(line=[0,0,0,40]),dict(line=[40,0,40,40])],
            templates=[dict(symbol=dict(offsets=[[0,20],[0,-20]]))])
        self.part=dict(ref="C7",part="DCS104M26Y5UF6FJ5A0",symbol="1nF",land="1nF",
            desc="容值:100nF;精度:±20%;",catalogue="100nF ±20%",pins=[["2","A",""]])

    def test_units(self):
        self.assertEqual(nominal("0.1µF","C"),Decimal("1e-7"))
        self.assertEqual(nominal("8.2kΩ","R"),Decimal("8200"))
        self.assertNotEqual(nominal("1m","R"),nominal("1M","R"))
        self.assertIsNone(nominal("100","C"))
        self.assertIsNone(nominal("1uF","R"))

    def test_corroboration(self):
        self.assertEqual(mismatch(self.part)["new"],"100nF")
        for props in (dict(part="different"),dict(desc=""),dict(land="10nF"),
                      dict(catalogue="47nF"),dict(desc="容值:1nF;"),
                      dict(land="100nF",symbol="0.1uF")):
            self.assertIsNone(mismatch(dict(self.part,**props)))

    def test_codes(self):
        self.assertEqual(designation("MFR0W4F2002A50","R"),Decimal("20000"))
        self.assertEqual(designation("MFR-25FTE52-47K","R"),Decimal("47000"))
        self.assertIsNone(designation("MFR0W4F2002","R"))
        self.assertIsNone(designation("MFR0W4F2002A50","C"))

    def test_omission_requires_geometry(self):
        self.assertTrue(missing(self.view)["review"])
        self.assertFalse(missing(dict(self.view,wires=[]))["review"])
        self.assertFalse(missing(dict(self.view,symbols=["C1","C2"]))["review"])
        both=dict(self.view,symbols=["C1","C2"],footprints=["C1","C2"],
                  tracks=[dict(a=[0,1],b=[30,2],net="A")])
        self.assertTrue(missing(both)["review"])
        self.assertFalse(missing(dict(both,padViaCenters=[[0,1]]))["review"])

    def test_direct_flag_pair(self):
        v=dict(self.view,occupied=[[0,0],[0,40]],wires=[dict(line=[0,0,0,40])])
        self.assertTrue(missing(v)["flagPair"])
        self.assertFalse(missing(dict(v,pins=[[0,0,"GND"]]))["review"])

    def test_array_not_reference(self):
        v=dict(self.view,symbols=[],footprints=[],
               wires=[dict(line=[1,y,40,y]) for y in range(6)],
               tracks=[dict(a=[1,y],b=[40,y],net="K") for y in range(6)])
        self.assertTrue(missing(v)["array"])
        self.assertEqual(missing(v)["hints"],[])
        self.assertFalse(missing(dict(v,tracks=[]))["array"])

    def test_post_scan(self):
        clean=dict(self.view,wires=[])
        report=scan(clean,[self.part])
        self.assertEqual(len(report["wrong"]),1)
        self.assertEqual(len(report["opens"]),1)
        good=dict(self.part,pins=[["2","A","A"]],land="100nF",symbol="100nF")
        residual=scan(self.view,[good])
        self.assertFalse(residual["wrong"] or residual["opens"])
        self.assertTrue(residual["missing"]["review"])

    def test_report_scopes(self):
        data=json.loads(Path(__file__).with_name("summary.json").read_bytes())
        cases=data["cases"]
        self.assertEqual(data["scope"],"development")
        self.assertEqual(len({r["case"] for r in cases}),data["reopened"])
        self.assertEqual(len({r["index"] for r in cases}),data["distinctSources"])
        self.assertEqual(len({r["index"] for r in cases if r["normalAlert"]}),data["controlAlerts"])
        for key in ("sites","exactSites"):
            self.assertEqual(data[key],sum(r[key] for r in cases))
        triples=[r for r in cases if r["sites"]==3]
        self.assertEqual(data["triples"],len(triples))
        self.assertEqual(data["triplePass"],sum(r["verified"] for r in triples))
        for record in [*cases,data["residualProbe"],data["continuation"]]:
            self.assertFalse(record["release"])
            self.assertTrue(record["injectionVerified"])
            if record["written"]:
                self.assertTrue(record["unselected"] and record["correctionVerified"])
                self.assertNotEqual(record["rollback"],record["verified"])
                if record["verified"]:
                    self.assertTrue(record["gate"] and not record["residualAlert"])
                    self.assertEqual(record["originalChecks"],record["reopenChecks"])
        trial=data["residualProbe"]
        self.assertTrue(trial["residualExact"] and trial["rollback"] and not trial["gate"])
        parent=next(r for r in cases if r["case"]==data["continuation"]["case"])
        self.assertTrue(parent["residualExact"] and parent["rollback"])


if __name__=="__main__":
    unittest.main()
