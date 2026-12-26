"""Scoring policy regressions for reconstructed versus unselected objects."""
from symmetry import fair
from smoke import fixture
from bench import parse_pair, serial, remove
import xml.etree.ElementTree as ET


def test_symmetric_display_exemption_only_for_added():
    d=parse_pair(fixture())
    remove(d,"R2")
    damaged=serial(d)
    result=parse_pair(fixture())
    ET.SubElement(result["brd"].find(".//element[@name='R2']"),"attribute",name="NAME",x="11",y="3")
    saved=serial(result)
    assert fair(fixture(),damaged,saved)
    assert not fair(fixture(),fixture(),saved)
    assert fair(fixture(),damaged,{k:v.replace(b'R2',b'R90001') for k,v in saved.items()})
    result["brd"].find(".//element[@name='R2']").set("value","22k")
    assert not fair(fixture(),damaged,serial(result))


def test_reconstructed_part_does_not_hide_other_changes():
    original=fixture()
    d=parse_pair(original)
    remove(d,"R2")
    changed=parse_pair(original)
    changed["brd"].find(".//element[@name='R1']").set("x","150")
    assert not fair(original,serial(d),serial(changed))
