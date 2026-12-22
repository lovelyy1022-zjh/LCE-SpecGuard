from copy import deepcopy
import pytest

from stats_manual import ROOT,read,validate,compare


def test_pairing():
    data=[]
    for a,b,f in [(True,False,True),(False,True,True),(False,True,False)]:
        data.append(dict(fault=f,guarded=dict(correct=a,hit=f and a),manual=dict(correct=b,hit=f and b)))
    assert compare([data],"guarded","correct",100)==dict(n=3,gained=2,lost=1,pp=33.33,interval=[33.33,33.33])
    assert compare([data],"guarded","hit",100)==dict(n=2,gained=1,lost=1,pp=0.0,interval=[0.0,0.0])


@pytest.mark.parametrize("key,value",[("size",7),("position",5),("family","bus"),("fault",None),("driverCorrect",1)])
def test_wrong_link(key,value):
    r=read(ROOT/"paired.json")
    validate(r)
    r["boards"]["m01"]["items"][0][key]=value
    with pytest.raises(ValueError):
        validate(r)


def test_omissions_and_unearned_hits():
    result=read(ROOT/"paired.json")
    for track in ("guarded","rule","manual"):
        r=deepcopy(result)
        x=r["boards"]["m01"]["items"][0][track]
        x["hit"]=not x["hit"]
        with pytest.raises(ValueError):
            validate(r)
    result["boards"]["m01"]["items"].pop()
    with pytest.raises(ValueError):
        validate(result)
    result["boards"].pop("m01")
    with pytest.raises(ValueError):
        validate(result)
