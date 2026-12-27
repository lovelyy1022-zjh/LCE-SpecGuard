"""Exercise only synthetic ledgers. Neither a model nor a private run is needed."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import shutil
import subprocess

import pytest


def load(name, file):
    spec = spec_from_file_location(name, file)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


here = Path(__file__).resolve().parent
page = load("single_page", here / "view_single.py")
fixture = load("paired_fixture", here.parent / "branchwise09" / "test_view_branch.py")


def sample():
    report = fixture.sample()
    for i, row in enumerate(report["rows"]):
        row["local"] = ["open:R3.1", "value:C7"] if i == 4 else ["open:C6.1"] if i == 2 else []
        row["localOK"] = i == 4
        row["inputDevices"] = 3
        row["proofs"] = {"C7": dict(single=i in (1, 2, 4), secret="UNUSED_PRIVATE_FIELD")}
        items = []
        if i in (0, 1, 2, 4):
            items.append(dict(ref="R7", assessed=i != 0, validMask=i != 0, proof=i in (2, 4),
                              blocked=i in (1, 4), matched=i == 2, secret="UNUSED_PRIVATE_FIELD",
                              result=["unconstrained", "extreme masked discrepancy", "confirmed", "",
                                      "decoded nominal contradicts installed value"][i]))
        if i == 1:
            items.append(dict(ref="R88", assessed=True, validMask=False, proof=False,
                              blocked=False, matched=False, result="estimate only"))
        row["scan"].update(scanned=len(items), devices=items)
        row["finalScan"] = deepcopy(row["scan"])
    return report


def test_theme_and_sanitization():
    report = sample()
    payload = "</script><script>alert('x')</script>&"
    report["rows"][1]["scan"]["devices"][0]["result"] = payload
    report["rows"][1]["local"] = [payload]
    html = page.render(report)
    for title in ("单侧料号与逐件遮值复查", "00549b9", "逐件阻断", "局部副本", "未改器件逐项记录"):
        assert title in html
    for old in ("8296cc5", "UNUSED_PRIVATE_FIELD", ".innerHTML", payload):
        assert old not in html
    assert html.count("</script>") == 2
    body = json.loads(html.split('id="records">')[1].split("</script>")[0])
    assert body["rows"][1]["scan"]["devices"][0]["result"] == payload
    assert body["rows"][1]["local"] == [payload]


@pytest.mark.parametrize("field", ["assessed", "blocked", "proof", "matched", "validMask"])
def test_reject_string_booleans(field):
    report = sample()
    report["rows"][1]["scan"]["devices"][0][field] = "false"
    with pytest.raises(ValueError, match="device flags"):
        page.project(report)


def test_invalid_counts_and_flags():
    report = sample()
    row = report["rows"][1]
    row["scan"]["scanned"] += 1
    with pytest.raises(ValueError, match="device count"):
        page.project(report)
    row["scan"]["scanned"] -= 1
    row["proofs"]["C7"]["single"] = 1
    with pytest.raises(ValueError, match="single proof"):
        page.project(report)
    row["proofs"]["C7"]["single"] = True
    row["local"] = ["open:U1.3"] * 2
    with pytest.raises(ValueError, match="duplicate local action"):
        page.project(report)
    row["local"] = []
    row["scan"]["devices"][0]["ref"] = "R88"
    with pytest.raises(ValueError, match="device reference"):
        page.project(report)


def test_no_equivalence_without_local_copy():
    report = sample()
    report["rows"][0]["localOK"] = True
    with pytest.raises(ValueError, match="local score"):
        page.project(report)


@pytest.mark.skipif(not shutil.which("node"), reason="Node optional for page arithmetic")
def test_counting_and_filters():
    script = page.LOGIC + "\nconst data=" + json.dumps(page.project(sample())) + ";\n" + r"""
const assert=require('assert').deepStrictEqual;
const rows=data.rows,rs=rows.filter(r=>r.group==='main');
const q=deviceStats(rs), c=metrics(rs,'C');
assert([q.total,q.unique,q.valid,q.assessed,q.proof,q.matched],[5,3,3,4,2,1]);
assert([q.blocked,q.blockedCases,q.single,q.singleLocations,q.singleBoards],[2,2,3,2,2]);
assert([q.singleFaults,q.localCases,q.local,q.localOnly,q.localOps],[1,2,3,1,2]);
assert([q.input,q.scored,q.equivalent,q.held],[21,2,1,1]);
assert(c.repair,[3,6]);assert(c.accuracy,[6,7]);assert(c.falseAlarm,[1,1]);
assert(c.locate,[7,8]);assert(c.error,[0,3]);assert(c.refused,[2,5]);
assert(pair(rs,'A','B').blocked,[1,2]);assert(pair(rs,'B','C').rescued,1);
assert(usd(cost(rows),data.scale),'$0.0000108');
const f={group:'main',version:'C'};
const expect={singleProof:3,singleFault:1,masked:4,assessed:3,notAssessed:1,
 validMask:3,noMask:2,proof:2,matched:1,blocked:2,estimate:1,unconstrained:1,local:2,localOnly:1,
 localEquivalent:1,localHeld:1};
assert(Object.keys(expect),Object.keys(selectors));
for(const [focus,n] of Object.entries({...expect,free:2,triple:1,through:1,newCandidate:2})){
 assert(count(rows,r=>eligible(r,{...f,focus})),n);
}
assert(count(rows,r=>eligible(r,{...f,focus:'all',search:'r88'})),1);
assert(count(rows,r=>eligible(r,{...f,focus:'localOnly',search:'r3.1'})),1);
assert(count(rows,r=>eligible(r,{...f,focus:'localOnly',board:'p01'})),0);
assert(deviceStats([]).total,0);assert(deviceStats([]).results,[]);
assert(metrics(rows.slice(7),'C').locate,[1,1]);assert(ratio([0,0]),'');
"""
    run = subprocess.run(["node", "-"], input=script.encode(), capture_output=True, check=False)
    assert run.returncode == 0, run.stderr.decode("utf8", "replace")


@pytest.mark.skipif(not shutil.which("node"), reason="Node optional for UI smoke test")
def test_rendered_page_filters():
    html = page.render(sample())
    data = html.split('id="records">')[1].split("</script>")[0]
    js = html.split("<script>")[1].split("</script>")[0]
    mock = r"""
const assert=require('assert').deepStrictEqual;
class Element{
 constructor(){this.children=[];this.value='';}
 replaceChildren(){this.children=[];}
 append(x){this.children.push(x)}
 setAttribute(){}
 add(x){if(!this.children.length)this.value=x.value;this.children.push(x)}
}
class Option{constructor(label,value){this.value=value}}
const map={},document={createElement:()=>new Element(),getElementById:id=>map[id]||(map[id]=new Element())};
const el=document.getElementById;
el('group').value='main';el('version').value='C';
el('records').textContent=""" + json.dumps(data) + ";\n"
    code = mock + js + r"""
assert(el('special').children.length,3);
assert(el('cases').children.length,7);
el('focus').value='localOnly';el('focus').onchange();assert(el('cases').children.length,1);
el('group').value='residual';el('group').onchange();assert(el('cases').children.length,2);
el('reset').onclick();assert(el('cases').children.length,7);
"""
    run = subprocess.run(["node", "-"], input=code.encode(), capture_output=True, check=False)
    assert run.returncode == 0, run.stderr.decode("utf8", "replace")
