"""Generated EAGLE fixtures only. No source archive, model or network dependency."""
from collections import Counter
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from field09.blind import prepare, eligible, score


def fixture(values=("4.7k","0.1uF","100")):
    sch = ET.fromstring('<eagle><drawing><schematic><libraries><library name="lib">'
        '<devicesets><deviceset name="generic"><devices><device name="" package="P">'
        '<connects><connect gate="G" pin="A" pad="1"/><connect gate="G" pin="B" pad="2"/>'
        '</connects></device></devices></deviceset></devicesets></library></libraries>'
        '<parts/><sheets><sheet><instances/><nets/></sheet></sheets></schematic></drawing></eagle>')
    brd = ET.fromstring('<eagle><drawing><board><elements/><signals/>'
        '<plain><wire x1="3" x2="8" y1="1" y2="9"/></plain></board></drawing></eagle>')
    nets, signals = [], []
    for name in ("VIN", "GND"):
        net = ET.SubElement(sch.find(".//nets"), "net", name=name)
        seg = ET.SubElement(net, "segment")
        ET.SubElement(seg, "wire", x1="1", y1="1", x2="3", y2="4")
        nets.append(seg)
        signal = ET.SubElement(brd.find(".//signals"), "signal", name=name)
        ET.SubElement(signal, "wire", x1="2", y1="3", x2="4", y2="4")
        signals.append(signal)
    poly = ET.SubElement(signals[0],"polygon")
    for x,y in (("0","0"),("1","0"),("1","1"),("0","1")):
        ET.SubElement(poly, "vertex", x=x, y=y)
    for i, value in enumerate(values,1):
        r = ("C" if value.endswith("F") else "R")+str(i)
        ET.SubElement(sch.find(".//parts"), "part", name=r, value=value,
                      device="", deviceset="generic", library="lib")
        ET.SubElement(sch.find(".//instances"), "instance", part=r, gate="G", x=str(i), y="4")
        ET.SubElement(brd.find(".//elements"), "element", name=r, value=value, package="P", x=str(i), y="2")
        for j in range(2):
            ET.SubElement(nets[j], "pinref", part=r, gate="G", pin="AB"[j])
            ET.SubElement(signals[j], "contactref", element=r, pad=str(j+1))
    return dict(sch=ET.tostring(sch), brd=ET.tostring(brd))


def cases(root):
    return json.loads((root/"truth"/"manifest.json").read_bytes())["cases"]


def read(folder):
    return {ext:(folder/("board."+ext)).read_bytes() for ext in ("sch","brd")}


def answer(folder, sites, pair=None, draft=False):
    folder.mkdir(parents=True, exist_ok=True)
    (folder/"prediction.json").write_text(json.dumps(dict(alarm=bool(sites),sites=sites)), encoding="utf8")
    for ext, data in (pair or {}).items():
        (folder/(("draft" if draft else "board")+"."+ext)).write_bytes(data)


def test_generation_balanced_deterministic_separate_and_blind(tmp_path):
    a,b = tmp_path/"a",tmp_path/"b"
    pair = fixture()
    assert eligible(pair) == ["C2","R1","R3"]
    rep = prepare({"secret-board":pair}, a)
    assert rep == prepare({"secret-board":pair}, b)
    assert rep["total"] == 16 and rep["normal"] == 3 and rep["defects"] == 10
    assert rep["residual"] == dict(n=3,normal=1,defects=2)
    assert cases(a) == cases(b)
    multi = []
    seen = set()
    for case,row in cases(a).items():
        assert re.fullmatch("[0-9a-f]{24}",case)
        path = a/"inbox"/case
        assert sorted(p.name for p in path.iterdir()) == ["board.brd","board.sch"]
        data = read(path)
        seen.add(tuple(data.values()))
        for ext, raw in data.items():
            assert b"secret-board" not in raw and case.encode() not in raw
            assert raw.startswith(b'<?xml')
            assert list(w.attrib for w in ET.fromstring(raw).iter("wire")) == [
                w.attrib for w in ET.fromstring(pair[ext]).iter("wire")]
        assert read(a/"truth"/"originals"/row["origin"]) == pair
        if len(row["sites"]) == 2:
            refs = [s.split(":")[1].split(".")[0] for s in row["sites"]]
            assert refs[0] != refs[1]
            multi.append(row["kind"])
        if row["group"] == "residual":
            ref,pad = row["repaired"].split(":")[1].split(".")
            assert ET.fromstring(data["brd"]).find(
                f".//contactref[@element='{ref}'][@pad='{pad}']") is not None
        for site in row["sites"]:
            if site.startswith("lost:"):
                ref = site.split(":")[1]
                for ext,tag,key in (("sch","part","name"),("sch","instance","part"),("sch","pinref","part"),
                                    ("brd","element","name"),("brd","contactref","element")):
                    assert not any(n.get(key)==ref for n in ET.fromstring(data[ext]).iter(tag))
    assert len({v["repaired"] for v in cases(a).values() if v["group"]=="residual"}) == 1
    assert len(seen) == 16
    assert Counter(multi) == Counter(["common-open","common-value","open-open","lost-open"])
    with pytest.raises(FileExistsError):
        prepare({"new":pair}, a)


def test_exact_recovery_with_reordered_objects_and_equal_values(tmp_path):
    pair = fixture()
    root, out = tmp_path/"trial", tmp_path/"answers"
    prepare({"x":pair}, root)
    for key, row in cases(root).items():
        fixed = {}
        for ext, raw in pair.items():
            obj = ET.fromstring(raw)
            for tag in ("parts","instances","elements","signals"):
                parent = obj.find(".//"+tag)
                if parent is not None:
                    parent[:] = list(reversed(parent))
            fixed[ext] = ET.tostring(obj).replace(b"4.7k",b"4700").replace(b"0.1uF",b"100nF")
        answer(out/key,row["sites"],fixed if row["sites"] else None)
    stats = score(root,out)
    assert stats["hits"] == stats["fullyRestored"] == stats["exactSets"] == 10
    assert stats["siteHits"] == stats["reportedSites"] == stats["sites"] == 14
    assert stats["multi"]["fullyRestored"] == stats["multi"]["defects"] == 4
    assert stats["correct"] == 13 and stats["falseAlerts"] == stats["misrepair"] == 0
    assert stats["residual"]["siteHits"] == stats["residual"]["fullyRestored"] == 2
    assert stats["residual"]["normal"] == 1 and len(stats["rows"]) == 16
    assert score(root,out) == stats


def test_partial_wrong_collateral_and_draft_are_distinct(tmp_path):
    root, out = tmp_path/"trial",tmp_path/"answers"
    pair = fixture()
    prepare({"x":pair},root)
    for key,row in cases(root).items():
        name=row["kind"]
        if row["group"]=="residual":
            continue
        if name=="common-open":
            ref = row["sites"][0].split(":")[1]
            bad = read(root/"inbox"/key)
            damaged = ET.fromstring(bad["brd"])
            # Restore the open, retain exactly the two-domain mismatch.
            restored = ET.fromstring(pair["brd"])
            node = f".//element[@name='{ref}']"
            restored.find(node).set("value",damaged.find(node).get("value"))
            candidate=dict(sch=bad["sch"],brd=ET.tostring(restored))
            answer(out/key,[row["sites"][1]],candidate)
            answer(out/key,[row["sites"][1]],pair,True)
        elif name=="value":
            # Unselected geometry changed despite a correct electrical repair.
            obj=ET.fromstring(pair["brd"])
            polygon=obj.find(".//polygon")
            polygon[1],polygon[2]=polygon[2],polygon[1]
            answer(out/key,row["sites"],dict(pair,brd=ET.tostring(obj)))
        elif name=="notation":
            answer(out/key,["common:R99"],read(root/"inbox"/key))
        elif name=="open":
            answer(out/key,[],{"sch":pair["sch"]})
        else:
            answer(out/key,[])
    result=score(root,out)
    assert result["partial"] == result["collateral"] == result["invalidWrites"] == 1
    assert result["misrepair"] == 3 and result["written"] == 4
    assert result["normalWrites"] == 1 and result["fullyRestored"] == 0
    assert result["draft"]["fullyRestored"] == 1 and result["falseAlerts"] == 1
    assert result["residual"]["failed"] == 3 and result["residual"]["correct"] == 0
    partial, = [r for r in result["rows"] if r["boardAudit"]["partial"]]
    assert partial["boardAudit"]["remaining"][0].startswith("common:")


def test_only_verified_passives_singleton_and_tampering(tmp_path):
    pair = fixture(("1M",))
    assert not eligible(dict(pair,brd=pair["brd"].replace(b"1M",b"10K")))
    assert not eligible(dict(pair,brd=pair["brd"].replace(b'pad="1"',b'pad="2"')))
    assert not eligible(dict(pair,sch=pair["sch"].replace(b'pad="1"',b'pad="2"')))
    root=tmp_path/"one"
    stats = prepare({"one":pair},root)
    assert stats["n"] == 8 and stats["normal"] == 3
    assert stats["residual"]["n"] == 3
    assert score(root,tmp_path/"absent")["failed"] == 8
    key = next(iter(cases(root)))
    (root/"inbox"/key/"board.brd").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="sealed pair"):
        score(root,tmp_path/"absent")
    (root/"truth"/"manifest.json").write_text("{}", encoding="ascii")
    with pytest.raises(ValueError, match="seal"):
        score(root,tmp_path/"absent")


def test_no_target_rejects_before_publishing_and_invalid_responses_are_failures(tmp_path):
    pair = fixture(("1k","10nF"))
    root = tmp_path/"test"
    broken = dict(pair, brd=pair["brd"].replace(b'pad="1"', b'pad="2"'))
    with pytest.raises(ValueError, match="no eligible"):
        prepare({"a":pair, "b":broken},root)
    assert not (root/"inbox").exists() and not (root/"truth").exists()
    prepare({"a":pair},root)
    for key in cases(root):
        f = tmp_path/"out"/key
        f.mkdir(parents=True)
        (f/"prediction.json").write_text('{"alarm":true,"alarm":false,"sites":[]}',encoding="ascii")
    result = score(root,tmp_path/"out")
    assert result["correct"] == result["hits"] == result["falseAlerts"] == 0
    assert result["failed"] == result["n"] == 13
