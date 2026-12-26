import json
from pathlib import Path
import sys
from copy import deepcopy

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from rail_review import output_condition, cross_rail


def cap(net,x):
    return dict(kind="C",sch=x,pcb=x,pads={"1":(net,[net]),"2":("GND",["GND"])})


def sample():
    return (dict(devices=[["LDO","MIC5225-3.3",
             [["IN","5V"],["GND","GND"],["EN","5V"],["OUT","3V3"]]]]),
            {"C10":cap("3V3","100nF"),"C20":cap("5V","10uF")})


def test_only_supported_output():
    f,p = sample()
    assert output_condition(f,p,"C10")["parallelF"] == 0
    assert output_condition(f,p,"C20") is None
    p["C30"] = cap("3V3","1uF")
    assert abs(output_condition(f,p,"C10")["parallelF"] - 1e-6) < 1e-12
    p["C30"]["pcb"] = "10pF"
    assert output_condition(f,p,"C10") is None


def test_ambiguous_rail_disabled_or_unknown():
    for mode in ("dual","off","other"):
        f,p = sample()
        if mode == "dual":
            f["devices"].append(deepcopy(f["devices"][0]))
        elif mode == "off":
            f["devices"][0][2][2][1] = "GND"
        else:
            f["devices"][0][1] = "MIC5225-1.8"
        assert output_condition(f,p,"C10") is None


def test_cross_rail_only():
    f,p = sample()
    saved = deepcopy(p)
    t = dict(chosen=1e-5,ref="C10",source="peer evidence",missing=False)
    sites = ["common:C10"]
    assert cross_rail(f,p,sites,[t]) == ["C10"]
    assert p == saved
    assert not cross_rail(f,p,sites,[dict(t,source="fixed")])
    assert not cross_rail(f,p,["value:C10"],[t])
    p["C30"] = cap("3V3","10uF")
    assert not cross_rail(f,p,sites,[t])


def test_postseal_ledger():
    report = json.loads((HERE/"report.json").read_bytes())
    post = json.loads((HERE/"rail_post.json").read_bytes())
    exposure = json.loads((HERE/"exposure.json").read_bytes())
    assert post["seal"] == report["seal"] == exposure["seal"] and post["postHoc"]
    records = {r["id"]:r for r in report["rows"]}
    for row in post["flagged"]:
        r = records[row["id"]]
        assert r["final"]["written"] and r["group"] == "main"
        assert row["good"] == r["final"]["ok"] and row["normal"] == (not r["truth"])
    for item in post["conditions"]:
        assert item["reviewRequired"]
        for r in item["measurements"]:
            assert abs(r["hold_s"]/r["analytic"]["hold_s"]-1) <= .001
    t = exposure["totals"]
    rows = [r for b in exposure["boards"].values() for r in b["examples"]]
    assert t["found"] == len(rows) and t["complete"] == sum(r["complete"] for r in rows)
    assert t["bounded"] == sum(r["complete"] and r["constrained"] for r in rows)
