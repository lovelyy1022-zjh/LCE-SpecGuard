"""No credentials, XML archives, model calls or simulator installations required."""
from fractions import Fraction
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import nominal_engine as n
from duel import stamp
import measure
import spicecheck


def part(k="R",value="10K",ns=("VCC","SCL"),ds="R",pkg="0603"):
    return dict(kind=k,sch=value,pcb=value,library=ds,pkg=pkg,ambiguous=False,
                pads={str(i):(net,[net]) for i,net in enumerate(ns,1)})


def estimate(r="R1",q=4700):
    return dict(ref=r,preferred=q,role="pullup",low=1000,high=10000,basis="symmetry")


class Inverse(unittest.TestCase):
    def test_target_redaction(self):
        p=part(value="73191",ds="73191OHM")
        others=dict(R1=p,R2=part(value="4.7K",ns=("VCC","SDA")))
        msg=n.prompt((dict(devices=[]),others,dict(R1=p)))
        self.assertNotIn(b"73191",msg)
        body=json.loads(json.loads(msg)["messages"][-1]["content"])
        self.assertEqual(body["masked"],[["R1","0603",["SCL","VCC"]]])
        self.assertEqual(body["visible"][0][0],"R2")
        self.assertIsNone(n.prompt((dict(devices=[]),others,{})))

    def test_counterpart(self):
        p=part(value="")
        refs=dict(R2=part(value="4.7K",ns=("VCC","SDA")))
        q,src,_=n.recommend("R1",p,refs,estimate(),None,[])
        self.assertEqual((q,src),(4700,"mirror"))
        refs["R2"]["pcb"]="1k"
        self.assertIsNone(n.recommend("R1",p,refs,estimate(),None,[])[0])

    def test_no_twin_by_rail_alone(self):
        p=part()
        refs=dict(R2=part(value="4.7K",ns=("VCC","SDA2")))
        self.assertEqual(n.peers("R1",p,refs)[0],set())

    def test_fixed_and_drift(self):
        p=part(value="100",ds="4.7KOHM")
        self.assertEqual(n.recommend("R1",p,{},None,None,[])[:2],(4700,"explicit"))
        self.assertIsNone(n.recommend("R1",part(),{},None,None,[])[0])

    def test_multiple_library_options(self):
        options=[dict(fixed="10K"),dict(fixed="100")]
        p=part(value="",ds="")
        self.assertIsNone(n.recommend("R1",p,{},None,None,options)[0])
        self.assertEqual(n.recommend("R1",p,{},estimate(q=10000),None,options)[:2],(10000,"model-library"))

    def test_decoupling_ambiguous(self):
        p=part(k="C",value="",ns=("VCC","GND"))
        refs={"C1":dict(p,sch="100n",pcb="100n"),"C2":dict(p,sch="10u",pcb="10u")}
        suggestion=estimate("C3",100000)
        self.assertIsNone(n.recommend("C3",p,refs,suggestion,None,[])[0])

    def test_unit_scale(self):
        self.assertEqual(n.quantity(n.marked(Fraction(2200),"C"),"C"),2200)
        guess=dict(role="decoupling",low=10,high=200000)
        reply=dict(allowed=[1e-7],runs=3,complete=True)
        with patch.object(spicecheck,"evaluate",return_value=reply) as sim:
            ok,meta=n.simulate("C",[100000],guess,None)
            self.assertTrue(ok)
            self.assertAlmostEqual(sim.call_args.args[1][0],1e-7)
            self.assertGreaterEqual(meta["count"],3)
            self.assertAlmostEqual(meta["bounds"][1],2e-7)

    def test_wrong_role_and_failed_simulator(self):
        with patch.object(spicecheck,"evaluate",return_value=dict(allowed=[],runs=0,complete=False)) as sim:
            self.assertFalse(n.simulate("C",[10000],estimate(),None)[0])
            sim.assert_not_called()
            self.assertFalse(n.simulate("R",[4700],estimate(),None)[0])

    def test_stray_and_conflicting_estimates(self):
        for guesses in ([estimate("R8")],[estimate(),estimate()], [dict(estimate(),basis="insufficient")],
                        [dict(estimate(),high=1)], [dict(estimate(),low=float("nan"))]):
            self.assertEqual(n.estimates({"estimates":guesses},{"R1":None}),{})

    def test_precise_denominators(self):
        rows=[dict(truth=[],new=[]),dict(truth=["lost:C6","open:R1.2"],new=["lost:C90001","open:R1.2"])]
        m=measure.metrics(rows,"new")
        self.assertEqual((m["detected"],m["located"],m["exact"],m["total"],m["correct"]),(1,1,0,2,2))

    def test_correct_rejects_and_partial(self):
        rows=[dict(truth=["lost:C6"],final=dict(written=False)),
              dict(truth=["lost:R1","open:C2.1"],final=dict(written=True,ok=False,strict=False))]
        self.assertEqual(measure.repair(rows,"final"),dict(writes=1,ok=0,bad=1,strict=0,normalWrites=0))

    def test_published(self):
        f=HERE/"report.json"
        if not f.exists():
            self.skipTest("unpublished batch")
        data=json.loads(f.read_bytes())
        measure.verify_report(data)
        self.assertEqual(stamp(),data["revision"]["code"])
        data["rows"][0]["bill"]="999"
        with self.assertRaises(ValueError):
            measure.verify_report(data)


if __name__=="__main__":
    unittest.main()
