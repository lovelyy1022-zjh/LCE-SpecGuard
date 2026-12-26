"""Manufactured XML only. Never read a frozen case in unit tests."""
from pathlib import Path
import sys
from unittest.mock import patch

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import arbitrate
import blindwide
import counter
from reblind09.test_reblind_equivalence import fixture, raw


def review(*items, uncertain=False, raw_result=False, edit=None, **kw):
    doc=fixture()
    if edit:
        edit(doc)
    stage=dict(attest={"ok":True},pending=[],checks=[dict(ok=True,rolledBack=False)],
               outside=[],operating=[],wide={})
    stage.update(kw)
    screen=dict(unsafe=False,uncertainSlot=False,local=[])
    reply=dict(alerts=[dict(kind=k,ref=r,pad=p) for k,r,p in items],uncertain=uncertain)
    return arbitrate.arbitrate(raw(doc),stage,screen,reply,raw_result,"original")


def test_itemized():
    ok,_,e=review(("value","R3",""),("open","C1","1"))
    assert ok and [x["site"] for x in e]==["value:R3","open:C1.1"]
    assert all(x["cleared"] for x in e)


@pytest.mark.parametrize("bad",[("common","C1",""),("open","R3","3"),
                                 ("lost","R7",""),("value","C99","")])
def test_no_majority_override(bad):
    ok,_,e=review(("value","R3",""),bad)
    assert not ok and e[0]["cleared"] and not e[-1]["cleared"]


def test_global_objection():
    assert not review(uncertain=True)[0]
    assert not review(uncertain=True,operating=[dict(complete=True,violation=True)])[0]


def test_electrical_or_file_veto():
    alert=("value","R3","")
    assert not review(alert,outside=["R3"])[0]
    assert not review(alert,pending=["R3"])[0]
    assert not review(alert,attest={"ok":False})[0]
    assert not review(alert,checks=[dict(ok=False,rolledBack=True)])[0]
    assert not review(alert,edit=lambda d:d["brd"].find(".//element").set("value","1uF"))[0]
    with patch.object(arbitrate.unseen,"scan",return_value=[{"block":True}]):
        assert not review(raw_result=True)[0]


@pytest.mark.parametrize("typ,v,x",[("R","10K-1%",10000),("C",".1UF-CER",100000),
                                     ("C","0603",None),("C","6V3",None)])
def test_ratings(typ,v,x):
    assert counter.label(typ,v)==x


def test_mask_invariant():
    doc=fixture(tuple(f"R{i}" for i in range(1,18)))
    def packet():
        ctx=counter.old.base.context(raw(doc),dict(alerts=[],rules=[]))
        return blindwide.chunks(ctx)
    before=packet()
    assert len(before)==2
    for d in doc.values():
        for node in list(d.iter("part"))+list(d.iter("element")):
            node.set("value","77491K")
        for attr in d.iter("attribute"):
            attr.set("value","IDENTIFIER")
    assert packet()==before
    refs=[r for data in before.values() for r in blindwide.targets(data)]
    assert len(refs)==len(set(refs))==17
    assert all(b"77491" not in d and b"IDENTIFIER" not in d for d in before.values())
