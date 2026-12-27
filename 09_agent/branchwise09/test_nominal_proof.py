"""No network required. Running as a script also replays the local historical archive."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import nominal_proof as np
from branch_inputs import analyze
from reblind09.test_reblind_equivalence import fixture, raw


def label(doc, ref, maker, mpn):
    for area,tag in (("sch","part"),("brd","element")):
        node = doc[area].find(".//"+tag+"[@name='"+ref+"']")
        for old in node.findall("attribute[@name='MPN']"):
            node.remove(old)
        ET.SubElement(node,"attribute",name="MPN",value=mpn)
        ET.SubElement(node,"attribute",name="MF",value=maker)


@pytest.mark.parametrize("kind,maker,mpn,size,q",[
    ("R","Yageo","RC0603FR-071K07L","0603",1070),
    ("R","Vishay","CRCW06036K20FKEA","0603",6200),
    ("R","TE CONNECTIVITY","CRGH0603J10K","0603",10000),
    ("C","TDK","C1608X7R1E334K080AC","0603",330000),
    ("C","Vishay","VJ0603Y102KXBAC31","0603",1000),
    ("C","MURATA","GRM188R71C104KA01D","0603",100000),
    ("C","SAMSUNG","CL10A106MP8NNNC","0603",10000000),
    ("C","YAGEO","CC0603KRX7R9BB104","0603",100000),
    ("R","PANASONIC","ERJ8ENF1002V","1206",10000),
])
def test_codes(kind,maker,mpn,size,q):
    assert np._decode(kind,maker.upper(),mpn)[1:] == (size,q)
    assert not np._decode(kind,maker.upper(),mpn+"/ALT")
    assert not np._decode(kind,"UNKNOWN",mpn)
    assert not np._decode("R" if kind=="C" else "C",maker.upper(),mpn)


def test_proof_invariant_to_both_installed_values():
    doc = fixture(("R1",))
    label(doc,"R1","Yageo","RC0603FR-0710KL")
    args = ({"R1":{"estimate":4700,"valid":True}},)
    observed = []
    for a,b,conflict in [("4k7","4700",True),("10K","10000",False),("47k","1k",False)]:
        doc["sch"].find(".//part").set("value",a)
        doc["brd"].find(".//element").set("value",b)
        result = np.infer(raw(doc),"R1",*args)
        assert result["unique"] and result["q"] == 10000
        assert result["conflict"] == conflict
        assert result["alternatives"][0]["excluded"]
        observed.append(result["alternatives"])
    assert observed[0] == observed[1] == observed[2]


@pytest.mark.parametrize("issue",["variant","damaged","conflict","partial","package","fake","generated"])
def test_untrusted_identity(issue):
    doc = fixture(("R1",))
    label(doc,"R1","Vishay","CRCW06036K20FKEA")
    trials = []
    if issue=="variant":
        ET.SubElement(doc["sch"].find(".//part"),"variant",populate="no")
    elif issue=="damaged":
        parent = doc["brd"].find(".//signal")
        parent.remove(parent.find("contactref"))
    elif issue=="conflict":
        doc["brd"].find(".//attribute[@name='MPN']").set("value","CRCW060310K0FKEA")
    elif issue=="partial":
        obj = doc["sch"].find(".//part")
        obj.remove(obj.find("attribute[@name='MPN']"))
    elif issue=="package":
        label(doc,"R1","Vishay","CRCW02015K10FNED")
    elif issue=="fake":
        label(doc,"R1","Vishay","R0603")
    else:
        trials = [{"ref":"R1","missing":True}]
    check = np.infer(raw(doc),"R1",trials=trials)
    assert not check["unique"] and check["q"] is None and not check["conflict"]


def test_soft_consensus_never_specifies_missing_cap():
    data = raw(fixture(("C90001",)))
    trial = dict(ref="C90001",missing=True,votes=[dict(si=22e-12,evidence=["estimate","first"])])
    guess = {"C90001":dict(valid=True,estimate=22)}
    result = np.infer(data,"C90001",guess,[trial])
    assert not result["unique"] and not result["conflict"] and result["q"] is None
    assert len(result["alternatives"]) == 1 and result["alternatives"][0]["q"] == 22
    assert np.infer(data,"C90001",{"C90001":dict(valid=True,estimate=float("nan"))})["q"] is None
    json.dumps(result,allow_nan=False)


def usb(cross=False):
    doc = fixture(("R90001","R2","U1","J1"))
    s,b = doc["sch"],doc["brd"]
    for ref,model,pins in [("U1","RP2040",("USB_DP","USB_DM")),("J1","USB",("D+","D-"))]:
        ds = deepcopy(s.find(".//deviceset"))
        ds.set("name",model)
        for i,pin in enumerate(pins):
            ds.findall(".//connect")[i].set("pin",pin)
        s.find(".//devicesets").append(ds)
        part = s.find(".//part[@name='"+ref+"']")
        part.set("deviceset",model)
        part.set("value",model)
        b.find(".//element[@name='"+ref+"']").set("value",model)
    ns,bs = s.find(".//nets"),b.find(".//signals")
    ns.clear()
    bs.clear()
    for i,ref in enumerate(("R90001","R2")):
        for side,chip in enumerate(("U1","J1")):
            name = "LANE_"+str(i)+"_"+str(side)
            net = ET.SubElement(ET.SubElement(ns,"net",name=name),"segment")
            sig = ET.SubElement(bs,"signal",name=name)
            j = 1-i if cross and side else i
            label = (("USB_DP","USB_DM"),("D+","D-"))[side][j]
            for part,pin,pad in [(ref,str(side+1),str(side+1)),(chip,label,str(j+1))]:
                ET.SubElement(net,"pinref",part=part,pin=pin,gate="G")
                ET.SubElement(sig,"contactref",element=part,pad=pad)
    return doc


def test_inserted_usb_requires_correct_polarity_and_complete_opposite_lane():
    doc = usb()
    proof = np.infer(raw(doc),"R90001")
    assert proof["inserted"] and proof["unique"] and proof["q"] == 27 and proof["conflict"]
    assert not np.infer(raw(usb(cross=True)),"R90001")["unique"]
    other = doc["brd"].findall(".//signal")[-1]
    other.remove(other.find("contactref"))
    assert not np.infer(raw(doc),"R90001")["unique"]


def test_chip_and_matched_part_disagree():
    doc = usb()
    label(doc,"R2","Yageo","RC0603FR-0710KL")
    result = np.infer(raw(doc),"R2")
    assert not result["unique"] and not result["conflict"]
    assert result["reason"] == "incompatible specifications"
    assert all(x["excluded"] for x in result["alternatives"])


def test_timer_reports_conditions_but_does_not_prescribe_a_value():
    capacitor = dict(kind="C", pads={"1":("N1",["N1"]), "2":("GND",["GND"])})
    chip = ["LM5069MM-2","",[("TIMER","N1"),("GND","GND")]]
    parts = {"C1":capacitor}
    assert np._timer({"N1":[chip]},parts,"C1",capacitor)
    assert not np._timer({"N1":[chip,chip]},parts,"C1",capacitor)
    assert not np._timer({"N1":[chip]},dict(parts,C2=capacitor),"C1",capacitor)
    assert not np.infer({},"C1")["unique"]


def test_batch_uses_single_parse_and_anonymous_evidence(monkeypatch):
    data = raw(usb())
    calls = []
    original = np.analyze
    def observe(board):
        calls.append(1)
        return original(board)
    monkeypatch.setattr(np, "analyze", observe)
    np._parse.cache_clear()
    batch = np.infer_all(data)
    assert set(batch) == {"R90001","R2"}
    assert all(np.infer(data,r) == entry for r,entry in batch.items())
    assert calls == [1]
    assert "PART-" not in json.dumps(batch,allow_nan=False)


def replay():
    """Optional, offline, post-unseal historical run against intentpair09 only."""
    from collections import Counter
    from branch_inputs import read, b, sha

    root = Path(__file__).resolve().parents[2]/"artifacts"/"intentpair09"/"run1"
    obj = lambda path: json.loads(path.read_bytes())
    raw = (root/"truth"/"manifest.json").read_bytes()
    if sha(raw) != obj(root/"freeze.json")["seal"]:
        raise ValueError("changed historical labels")
    cases = json.loads(raw)["cases"]
    report = obj(root/"pair-report.json")
    if sha((root/"locked.json").read_bytes()) != report["seal"]:
        raise ValueError("changed record")
    originals = {}
    stats = Counter()
    boards = set()
    resolved = set()
    for row in report["rows"]:
        key = row["id"]
        labels = cases[key]
        if labels["group"] != "main":
            continue
        sites = labels["sites"]
        common = [site.split(":")[1] for site in sites if site.startswith("common:")]
        lost = [site.split(":")[1] for site in sites if site.startswith("lost:")]
        if sites and not common and not (lost and row["B"]["preview"]):
            continue
        data = b._seal_read(root/"inbox"/key, labels["files"])
        prior = obj(root/"revised"/key/"staged.json")["new"]
        args = prior["wide"], prior["trials"]
        if not sites:
            stats["controls"] += 1
            results = list(np.infer_all(data, *args).values())
            stats["controlTargets"] += len(results)
            stats["controlConflicts"] += sum(r["conflict"] for r in results)
            stats["controlUnique"] += sum(r["unique"] for r in results)
        trials = [("common", data, r, r) for r in common]
        if lost and row["B"]["preview"]:
            candidate = read(root/"loops"/key/"extended")
            added = set(analyze(candidate)[1]) - set(analyze(data)[1])
            if len(added) == 1:
                trials.append(("inserted", candidate, added.pop(), lost[0]))
        for mode, pair, ref, target in trials:
            out = np.infer(pair, ref, *args)
            stats[mode] += 1
            stats[mode+"Conflict"] += out["conflict"]
            stats[mode+"Hints"] += bool(out["alternatives"])
            stats[mode+"Unique"] += out["unique"]
            if not out["unique"]:
                continue
            origin = labels["origin"]
            boards.add(origin)
            resolved.add((origin,target))
            if origin not in originals:
                originals[origin] = analyze(read(root/"truth"/"originals"/origin))[1]
            clean = originals[origin][target]
            q = np.rated(clean["sch"],clean["kind"])
            stats[mode+"Correct"] += bool(q and q[0] == out["q"])
    print(json.dumps(dict(stats, boards=len(boards), resolvedSites=len(resolved)), sort_keys=True))


if __name__ == "__main__":
    replay()
