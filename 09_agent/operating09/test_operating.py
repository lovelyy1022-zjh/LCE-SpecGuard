"""Synthetic or previously used fixtures only; no inference network access."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import json
import random

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import cohort
import intent_engine as ie
import loadspice
from operating09 import paired
import opscore
import scorecard


def part(ns=("3V3","SCL"),val=""):
    return {"kind":"R","sch":val,"pcb":val,"library":"R","pkg":"0603","ambiguous":False,
            "pads":{str(i):(n,[n]) for i,n in enumerate(ns,1)}}


def model_row(r):
    return dict(ref=r,role="pullup",low=2100,high=47000,preferred=4700,basis="device_function")


def other(r):
    return dict(ref=r,first=dict(role="pullup",value=4700,basis="pin"),
                other=dict(role="divider",value=10000,basis="network"))


class TestIntent(unittest.TestCase):
    def test_no_value_or_design_identifier_in_mask(self):
        secret=part(val="341958")
        p=dict(secret,library="341958OHM")
        raw=ie.alternative_prompt((dict(devices=[]),{"R1":p},None,{"R1":p}))
        self.assertNotIn(b"341958",raw)
        body=json.loads(json.loads(raw)["messages"][1]["content"])
        self.assertEqual(set(body),{"masked","devices","visible"})
        self.assertEqual(body["visible"],[])
        self.assertEqual(body["masked"][0][0],"R1")

    def test_unpaired_estimates_rejected(self):
        r=model_row("R1")
        for xs in [[],[r,r],[dict(r,ref="R3")]]:
            self.assertFalse(ie.readings(dict(estimates=xs),dict(rows=[other("R1")]),{"R1"},{"R1"})[2])
        self.assertFalse(ie.readings(dict(estimates=[r]),dict(rows=[]),{"R1"},{"R1"})[2])

    def test_order_robust(self):
        targets={"R1":part(),"R2":part()}
        one=[model_row(k) for k in targets]
        two=[other(k) for k in targets]
        def result():
            return ie.readings(dict(estimates=one),dict(rows=two),targets,targets)
        a=result()
        one.reverse()
        two.reverse()
        self.assertEqual(a,result())
        self.assertTrue(a[2])
        self.assertEqual(a[1]["R2"][0][0],4700)

    def test_both_views_of_mirror(self):
        r=part()
        active=part(("3V3","SDA"),"4.7K")
        args=ie.hypotheses("R1",r,{"R2":active},None,[],model_row("R1"),
                           [(4700,"pullup","pin","first"),(10000,"pullup","network","other")])
        self.assertEqual(ie.choose("R1",*args,{4700,10000}),(4700,"paired"))
        self.assertIsNone(ie.choose("R1",*args,{10000})[0])

    def test_equal_support_never_breaks_tie_by_order(self):
        evidence={100:{"fixed":8},220:{"fixed":8}}
        for order in ([100,220],[220,100]):
            self.assertEqual(ie.choose("R1",order,evidence,{},None,[],None,set(order))[0],None)

    def test_ambiguous_capacitor_bank(self):
        evidence={100000:{"estimate":3,"first":3,"peer":1,"local":2}}
        self.assertIsNone(ie.choose("C1",[100000],evidence,{},None,[100000,10000000],None,{100000})[0])

    def test_current_supported_not_changed(self):
        self.assertEqual(ie.choose("R1",[4700],{4700:{"first":3}}, {},4700,[],None,{4700}),
                         (None,"observed supported"))

    def test_unknown_condition_cannot_eliminate(self):
        with patch.object(loadspice,"evaluate",return_value=dict(grounded=False)):
            v,proof=ie.run_conditions({},{},"R2",part(),[],[100,220],None)
        self.assertEqual(v,{100,220})
        self.assertFalse(proof)

    def test_unconstrained_vs_failed_condition(self):
        for complete,hard,expected in [(True,False,{100,220}),(True,True,{220}),(False,False,set())]:
            res=dict(grounded=True,condition={"mode":"divider"},complete=complete,constrained=hard,
                     reason="",allowed=[220],count=2,runs=2,cacheHits=0,results=[])
            with patch.object(loadspice,"evaluate",return_value=res):
                v,proof=ie.run_conditions({},{},"R2",part(),[],[100,220],None)
            self.assertEqual(v,expected)
            self.assertEqual(len(proof),1)

    def test_triple_plan(self):
        with patch.object(cohort,"paired_variants",return_value=[]),patch.object(
            cohort.b,"_inject",side_effect=lambda d,r,t,rng,**kw: t+":"+r):
            cases=list(cohort.variants({},["R1","C2","R2","R3"],random.Random(14)))
        self.assertEqual(len(cases),4)
        self.assertEqual(len({x[3][0] for x in cases}),4)
        for row in cases:
            self.assertEqual(len({x.split(":")[1] for x in row[3]}),3)

    def test_report(self):
        f=HERE/"report.json"
        if not f.exists():
            self.skipTest("awaiting sealed trial")
        data=json.loads(f.read_bytes())
        opscore.verify_report(data)
        self.assertEqual(paired.stamp(),data["revision"]["code"])
        self.assertEqual(cohort.core(),data["audit"]["code"])
        full=scorecard.summarize(data["rows"])
        self.assertEqual(full["triple"]["new"]["total"],144)
        self.assertEqual(full["main"]["new"]["total"],360)
        data["rows"][0]["bill"]="999"
        with self.assertRaises(ValueError):
            opscore.verify_report(data)


if __name__=="__main__":
    unittest.main()
