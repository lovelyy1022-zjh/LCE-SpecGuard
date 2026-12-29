"""Check guard scope, empty denominators and the post-unseal veto accounting."""
from pathlib import Path
import sys
import json
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from guarded import unresolved
from stage_recount import summary


def sample(field):
    return dict(
        sch=('<eagle><drawing><schematic><libraries><library name="m"><devicesets><deviceset name="C">'
             '<devices><device name="n" package="0603"><technologies><technology>'
             f'<attribute name="{field}" constant="no"/></technology></technologies>'
             '</device></devices></deviceset></devicesets></library></libraries><parts>'
             '<part name="C8" library="m" deviceset="C" device="n"/>'
             '</parts></schematic></drawing></eagle>').encode(),
        brd=b'<eagle><drawing><board><elements><element name="C8" package="0603"/></elements></board></drawing></eagle>')


@pytest.mark.parametrize("field", ["SPICEMODEL", "spiceprefix", "SpiceParam"])
def test_lost_metadata(field):
    pair = sample(field)
    assert unresolved(pair, ["lost:C8"]) == ["C8:simulation metadata"]
    assert not unresolved(pair, ["value:C8"])
    assert not unresolved(sample("VALUE"), ["lost:C8"])
    pair["brd"] = pair["brd"].replace(b"0603", b"0805")
    assert unresolved(pair, ["lost:C8"]) == ["C8:library"]


def test_veto_counts():
    scope = json.loads((HERE/"diagnostic.json").read_bytes())
    main = json.loads((HERE.parent/"staged09/report.json").read_bytes())
    assert scope["lock"] == main["lock"]
    held = {r["id"]: r for r in scope["blocked"]}
    reconcile = set()
    for r in main["rows"]:
        if r["id"] in held:
            reconcile.add(r["id"])
            c = r["C"]
            assert c["written"] and c["ok"] == held[r["id"]]["priorOK"]
            assert any(s.startswith("lost:") for s in c["edits"])
            c.update(written=False, ok=False, reasons=["metadata"], commonWritten=0)
    assert reconcile == set(held)
    scores = summary(main["rows"])
    assert all(scores[group]["C"] == values for group, values in scope["groups"].items())
