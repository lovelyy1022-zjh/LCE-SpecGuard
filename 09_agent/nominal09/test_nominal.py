from pathlib import Path
import json
import sys
import random
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import exclusive_vote as vote
import nominal_check as check
import nominal_run as run


def question():
    board=dict(devices=[["chip","",[[str(i),f"B{i}"] for i in range(6)]]],
        passives=[[f"R{i}","10k","10k","R","0603",["1","G",["G"]],
                   ["2",f"B{i}",[f"B{i}"] if i else []]] for i in range(6)],spans=[["R7","paired",["G","B1"],"R"]])
    return vote.chain.sol.body(dict(messages=[dict(role="system",content=vote.chain.AUDIT),
                 dict(role="user",content=json.dumps(board))],format=vote.chain.FORMAT))


def test_shuffle_excludes_every_original_position():
    for n in range(2,129):
        result=vote.shuffled(range(n),random.Random(n))
        assert sorted(result)==list(range(n))
        assert all(i!=v for i,v in enumerate(result))


def test_equivariant_decode_by_ref():
    raw=question()
    target={f"R{i}":"clear" for i in range(6)}
    target.update(R0="open",R1="common",R7="lost")
    for flip in (False,True):
        query,refs,codes=vote.build(raw,flip)
        assert vote.build(raw,flip)==(query,refs,codes)
        assert len(refs)==query["format"]["properties"]["votes"]["minItems"]
        out=vote.decode(dict(votes=[codes.index(target[r]) for r in refs]),refs,codes)
        assert out==target
        assert vote.chain.model_sites(vote.canonical(raw,out))=={"open:R0.2","common:R1","lost:R7"}


@pytest.mark.parametrize("value", [None,{},{"votes":[1,2]},{"votes":[0,1,False]},
    {"votes":[0,1,8]},{"votes":[0,1,2],"reason":"extra"},{"votes":[1,2,3,4]}])
def test_incomplete_or_ambiguous(value):
    assert vote.decode(value,["R1","C1","R2"],list(vote.CLASSES)) is None


def test_position_copy_changes_meaning():
    raw=question()
    out=[]
    for flipped in (False,True):
        _,refs,codes=vote.build(raw,flipped)
        out.append(vote.decode(dict(votes=[0]*len(refs)),refs,codes))
    assert all(out[0][k]!=out[1][k] for k in out[0])


def test_markings_hidden_from_prediction():
    target=dict(kind="R",pads={"1":("GND",["GND"]),"2":("S",["S"])},pkg="0603",
                ambiguous=False,library="1k",sch="1k",pcb="1k")
    first=check.infer([],{"R1":target},"R1",{})
    assert first==check.infer([],{"R1":dict(target,sch="50M",pcb="50M",library="50M")},"R1",{})
    assert check.compare(target,"bias",{"order":1e4},[],False)["state"]=="mismatch"
    assert check.compare(target,"bias",{"order":1e4,"selector":1e3},[],False)["state"]=="conflict"
    assert check.compare(target,"bias",{},[1e4],False)["state"]=="outlier"
    assert check.compare(target,"bias",{},[1e3],False)["expected"] is None
    assert check.compare(target,"bias",{},[],True)["state"]=="unreadable"


def test_untouched_not_erased_by_local_success():
    a=dict(state="match",q=100,evidence={"library":100})
    b=dict(state="mismatch",q=100,evidence={"model":1000})
    pair=dict(rows=dict(R1=a,C1=b))
    assert check.unchanged(pair,pair,["open:R1.1"])["holds"]==[
        "no independent nominal support","untouched nominal mismatch"]
    with pytest.raises(ValueError,match="inventory"):
        check.unchanged(pair,dict(rows=dict(R1=a)),["open:R1.1"])
    changed=dict(rows=dict(R1=a,C1=dict(a,q=1000)))
    assert "unchanged evidence drift" in check.unchanged(pair,changed,[])["holds"]


def test_unknown_is_not_a_confirmation():
    p=dict(rows=dict(R2=dict(evidence={},q=100,state="unknown")))
    checked=check.unchanged(p,p,[])
    assert not checked["complete"] and checked["holds"]==["no independent nominal support"]
