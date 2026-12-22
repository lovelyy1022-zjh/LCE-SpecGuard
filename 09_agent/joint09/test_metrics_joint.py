from copy import deepcopy
import pytest

from metrics_joint import ROOT, validate, read, counts, delta, bootstrap


def test_pairing_and_board_cluster():
    items=[]
    for old,new,fault in [(True,False,True),(False,True,True),(False,True,False)]:
        def response(ok):
            return dict(correct=ok,alert=fault and ok,hit=fault and ok,pending=False)
        items.append(dict(fault=fault,old=response(old),joint=response(new)))
    assert delta(items,"old","correct")==dict(n=3,gained=2,lost=1,pp=33.33)
    assert delta(items,"old","hit")==dict(n=2,gained=1,lost=1,pp=0.0)
    assert bootstrap([items],"old","correct",50)==[33.33,33.33]
    assert bootstrap([items],"old","hit",50)==[0.0,0.0]
    assert counts(items,"joint")["normalCorrect"]==1


@pytest.mark.parametrize("field,bad",[("family","bus"),("fault",None),("source","best"),
                                       ("modelDriver",1),("recheck","true")])
def test_wrong_object_or_route(field,bad):
    result=read(ROOT/"paired.json")
    validate(result)
    broken=deepcopy(result)
    broken["boards"]["j01"]["items"][0][field]=bad
    with pytest.raises(ValueError):
        validate(broken)


def test_denominator_and_alert_guard():
    result=read(ROOT/"paired.json")
    for track in ("old","rule","model","joint"):
        bad=deepcopy(result)
        item=bad["boards"]["j02"]["items"][0][track]
        item["hit"]=not item["hit"]
        with pytest.raises(ValueError):
            validate(bad)
    result["boards"]["j01"]["items"].pop()
    with pytest.raises(ValueError):
        validate(result)
    result["boards"].pop("j01")
    with pytest.raises(ValueError):
        validate(result)
