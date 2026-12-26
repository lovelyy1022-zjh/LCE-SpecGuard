"""Synthetic regression tests. Never starts an editor or accesses saved projects."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from proposal import prepare, reference, resolve
from accept import exact, grade, partial_verified


def track(name, y, start, end):
    return dict(primitiveId="private-" + name, net="private-net-" + str(y), layer=1,
                startX=start, startY=y, endX=end, endY=y, lineWidth=7)


def snapshot():
    lines, pads, errors = [], [], []
    for y in (8, 40):
        pair = [track("a" + str(y), y, 0, 32), track("b" + str(y), y, 62, 120)]
        lines.extend(pair)
        for x, line in zip((0, 120), pair):
            pads.append(dict(net=line["net"], x=x, y=y, layer=1))
            errors.append(dict(errorType="No Connection", obj1Type="Track", obj1=line["primitiveId"]))
    lines.append(track("unselected", 81, 0, 160))
    pcb = dict(lines=lines, pads=pads, vias=[], netNames=list({l["net"] for l in lines}),
               components=[], outline={}, counts={"arcs": 0})
    sch = dict(components=[], wires=[], netFlags=[], netLabels=[], netlist={"nets": []})
    return dict(pcb=pcb, sch=sch, pours=[], erc=dict(totalCount=0, violations=[]),
                drc=dict(detailed=dict(totalCount=4, violations=errors)))


class ProposalTests(unittest.TestCase):
    def setUp(self):
        self.state = snapshot()
        self.card = prepare(self.state)
        self.valid = reference(self.state)

    def test_anonymous_and_reorderable(self):
        self.assertEqual(len(self.card["candidates"]), 6)
        self.assertNotIn("private", json.dumps(self.card))
        self.assertNotIn("startX", json.dumps(self.card))
        self.state["pcb"]["lines"].reverse()
        self.assertEqual(self.card, prepare(self.state))
        self.valid["actions"].reverse()
        self.assertEqual(len(resolve(self.state, self.valid)), 2)
        self.valid["actions"] = []
        self.assertEqual(resolve(self.state, self.valid), [])

    def test_no_partial_duplicate_or_invented_geometry(self):
        actions = self.valid["actions"]
        wrong = next(r["id"] for r in self.card["candidates"] if not r["sameNet"])
        for bad in (actions[:1], [actions[0]] * 2, [dict(actions[0], candidate=wrong), actions[1]],
                    [dict(actions[0], x=17), actions[1]], [dict(actions[0], op="delete"), actions[1]]):
            with self.assertRaises(ValueError):
                resolve(self.state, dict(self.valid, actions=bad))
        with self.assertRaises(ValueError):
            resolve(self.state, dict(self.valid, metadata={}))

    def test_stale_unknown_and_varying_width(self):
        for change in (dict(lineWidth=8), dict(layer=2), dict(startY=11), dict(startX=5),
                       dict(net="other"), dict(endX=80)):
            state = deepcopy(self.state)
            state["pcb"]["lines"][0].update(change)
            with self.assertRaises(ValueError):
                resolve(state, self.valid)
            with self.assertRaises(ValueError):
                reference(state)
        self.state["drc"]["detailed"]["violations"].pop()
        with self.assertRaises(ValueError):
            prepare(self.state)

    def test_partial_writes_have_provenance(self):
        plan = resolve(self.state, self.valid)
        first = plan[0]
        current = deepcopy(self.state)
        y = first["ends"][0][1]
        current["pcb"]["lines"].append(track("bridge", y, 32, 62))
        remaining = {x["primitiveId"] for x in plan[1]["anchors"]}
        drc = current["drc"]["detailed"]
        drc["violations"] = [v for v in drc["violations"] if v["obj1"] in remaining]
        drc["totalCount"] = 2
        partial_verified(self.state, plan, dict(repaired=current), current)
        current["pcb"]["lines"][4]["endX"] += 10
        with self.assertRaises(ValueError):
            partial_verified(self.state, plan, dict(repaired=current), current)

    def test_partial_and_unselected_rejected(self):
        clean = deepcopy(self.state)
        clean["drc"]["detailed"] = dict(totalCount=0, violations=[])
        selected = [track("intact" + str(y), y, 0, 120) for y in (8, 40)]
        clean["pcb"]["lines"] = selected + clean["pcb"]["lines"][-1:]
        obs = dict(baseline=clean, broken=self.state, choice=selected, fills=0, cutFills=0)
        repaired = deepcopy(self.state)
        repaired["pcb"]["lines"] += [track("new" + str(y), y, 32, 62) for y in (8, 40)]
        repaired["drc"]["detailed"] = deepcopy(clean["drc"]["detailed"])
        edited = dict(fills=0, repaired=repaired)
        result = grade(obs, self.state, edited, repaired)
        self.assertTrue(result["copperEquivalent"])
        self.assertFalse(result["strict"])
        with self.assertRaises(ValueError):
            grade(obs, self.state, dict(edited, repaired=self.state), repaired)
        drift = deepcopy(repaired)
        drift["pcb"]["lines"][4]["primitiveId"] = "substitute"
        with self.assertRaises(ValueError):
            grade(obs, self.state, edited, drift)
        with self.assertRaises(ValueError):
            exact(repaired, drift)
        drift = deepcopy(repaired)
        drift["sch"]["wires"].append("extra")
        with self.assertRaises(ValueError):
            grade(obs, self.state, edited, drift)


if __name__ == "__main__":
    unittest.main()
