"""Negative controls for the separate post-study implicit power review."""
from xml.etree import ElementTree as ET
import pytest

from power_advance09 import pin


def example():
    s = ET.fromstring("""<eagle><schematic><libraries><library name="L">
        <symbols><symbol name="s"><pin name="VDD" direction="pwr"/></symbol></symbols>
        <devicesets><deviceset name="chip"><gates><gate name="P" symbol="s"/></gates>
        <devices><device name="" package="DIP"><connects>
        <connect gate="P" pin="VDD" pad="14"/>
        </connects></device></devices></deviceset></devicesets>
        </library></libraries><sheets><sheet><nets><net name="VDD">
        <segment><pinref part="C2" pin="1" gate="G"/></segment>
        </net></nets></sheet></sheets></schematic></eagle>""")
    return ({"sch": s}, ET.Element("part", name="IC3", library="L", deviceset="chip"),
            ET.Element("element", name="IC3", library="L", package="DIP"))


def test_implicit_positive_and_named_rail():
    data = example()
    assert pin(*data, "14", "VDD")
    assert not pin(*data, "14", "VCC")
    assert not pin(*data, "14", "PGOOD")
    data[2].set("package", "SIP")
    assert not pin(*data, "14", "VDD")


@pytest.mark.parametrize("element,key,value", [
    ("pin", "direction", "in"), ("connect", "pad", "14 15"), ("net", "name", "DATA"),
    ("pinref", "part", "IC3")])
def test_power_requires_explicit_support(element, key, value):
    data = example()
    data[0]["sch"].find(".//"+element).set(key, value)
    assert not pin(*data, "14", "VDD")


def test_explicit_override_and_multiple_mappings():
    doc, p, e = example()
    ET.SubElement(doc["sch"].find(".//segment"), "pinref", part="IC3", gate="P", pin="VDD")
    assert not pin(doc, p, e, "14", "VDD")
    ET.SubElement(doc["sch"].find(".//connects"), "connect", gate="P", pin="OTHER", pad="14")
    with pytest.raises(ValueError):
        pin(doc, p, e, "14", "VDD")


def test_public_replay():
    from pathlib import Path
    import json
    from hashlib import sha256
    here = Path(__file__).resolve().parent
    replay = json.loads((here/"power_replay.json").read_bytes())
    study = json.loads((here/"report.json").read_bytes())
    assert study["lock"] == replay["lock"] and replay["postStudy"]
    src = (here.parents[1]/"scripts/power_advance09.py").read_bytes().replace(b"\r\n", b"\n")
    assert replay["rule"] == sha256(src).hexdigest()
    ids = set(replay["extra"])
    assert len(ids) == len(replay["extra"]) and ids <= {r["id"] for r in study["rows"]}
    for group, result in replay["results"].items():
        cases = [r for r in study["rows"] if r["id"] in ids and r["group"] == group]
        assert len(cases) == result["extra"]
        assert sum(r["C"]["correct"] for r in cases) == result["correct"]
        assert all(not r["C"]["written"] and r["C"]["reasons"] == ["pin disagreement"] for r in cases)
        assert sorted({r["board"] for r in cases}) == result["boards"]
