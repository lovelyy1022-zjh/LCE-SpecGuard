from copy import deepcopy
import pytest
import root_engine as engine
from root_engine import HERE,pack,inspect_board,transact,item,changed,verify
from blind import cases,bind,oracle
from trial_root import validate,LOCK,load,sha,generate,canonical,request
from native_copy import clone,tree,marked,diagnose
from eagle_root import amount


def test_frozen_roundtrip(tmp_path):
    from post_trial import post_trial
    labels=generate(tmp_path/"inputs")
    summary=load(HERE/"paired.json")
    from trial_root import code,manifest
    with pytest.raises(ValueError, match="trial drift"):
        validate(tmp_path,summary["freeze"])
    cfg=load(LOCK)
    assert sha(LOCK)==summary["freeze"]
    assert code()==post_trial(cfg["code"])
    assert manifest(tmp_path/"inputs")==cfg["inputs"]
    assert canonical(labels)==cfg["labels"]
    assert len({v["shape"] for v in cfg["tasks"].values()})==36
    old_hits=hits=strict=0
    for k,b,y in cases():
        assert canonical(request(b))==cfg["tasks"][k]["requestHash"]
        truth=oracle(b,y)
        net=bind(b)
        assert truth==set(y["faults"].values())
        result=inspect_board(net)
        assert set(result["failed"])==truth
        hits+=len(truth)
        old_hits+=len(truth.intersection(inspect_board(net,True)["failed"]))
        edits=result["selected"]
        if edits:
            assert set(edits)==set(y["faults"])
            patched=changed(net,edits)
            verify(net,patched,result)
            assert not oracle(dict(b,parts=patched["parts"]),y)
            strict+=1
    assert (old_hits,hits,strict)==(24,30,20)


def test_same_product_hidden_fault():
    _,raw,key=next((k,b,y) for k,b,y in cases() if len(y["faults"])==2 and len(set(y["faults"].values()))==1)
    net=bind(raw)
    assert not inspect_board(net,True)["failed"]
    assert set(inspect_board(net)["failed"])==set(key["faults"].values())


def test_port_drift():
    _,raw,_=next(cases())
    next(iter(raw["parts"].values()))["nodes"]=["GND","GND"]
    with pytest.raises(ValueError):
        bind(raw)


def bank():
    return dict(parts={k:dict(kind="C",package="pkg",tol=.01,nodes=["V","GND"],value=v)
                       for k,v in [("C1",1),("C2",2)]},
                blocks={"V":dict(refs=["C1","C2"],mode="bank",drive=10,limits=[[.98,1.02]])},
                stock={"a":item("C",8,"pkg",1,2),"b":item("C",9,"pkg",5,9)})


def test_cost_cannot_select_between_causes():
    b=bank()
    r=inspect_board(b)
    assert r["action"]=="ambiguous" and not r["selected"]
    assert r["alternatives"]==[["C1"],["C2"]]
    b["parts"]["C2"]["locked"]=True
    assert inspect_board(b)["selected"]=={"C1":"a"}
    b["stock"]["a"]["stock"]=0
    assert not inspect_board(b)["selected"]


def test_overlapping_probes_refused():
    b=bank()
    b["blocks"]["another"]=b["blocks"]["V"]
    with pytest.raises(ValueError,match="overlapping"):
        inspect_board(b)


def test_stale_transaction(tmp_path,monkeypatch):
    b=bank()
    b["parts"]["C2"]["locked"]=True
    src=tmp_path/"src"
    dest=tmp_path/"copy"
    src.write_bytes(pack(b))
    def tamper(before,after,report):
        after["parts"]["C2"]["value"]=3
        verify(before,after,report)
    monkeypatch.setattr(engine,"verify",tamper)
    with pytest.raises(ValueError,match="collateral"):
        transact(src,dest)
    assert not dest.exists() and src.read_bytes()==pack(b)


def test_unmodelled():
    b=bank()
    b["blocks"]={}
    result=inspect_board(b)
    assert result["action"]=="partial" and not result["releaseReady"]


@pytest.mark.parametrize("label,value",[("1.87Mohm",1870000),("0.1µF",1e-7),("75K 1%",75000),("100uF/6V",1e-4)])
def test_amount(label,value):
    assert amount(label)==pytest.approx(value)


def test_clone_rejects_nested_output(tmp_path):
    src=tmp_path/"orig"
    src.mkdir()
    doc=src/"orig.eprj3"
    doc.write_text("{}")
    (src/"layout").write_bytes(b"example")
    before=tree(src)
    with pytest.raises(ValueError,match="unsafe"):
        clone(doc,src/"bad")
    copy=clone(doc,tmp_path/"test")
    copy.write_text("test")
    assert tree(src)==before and (copy.parent/"layout").read_bytes()==b"example"


def test_unknown_mark_never_corrected():
    assert marked("0603WAF2203T5E")=="220kΩ"
    assert marked("CL10B104KB8NNNC")=="100nF"
    x=dict(components=[dict(designator="C1",componentName="unknown",value="1nF",pinCount=2,footprint="C0603")],
           netlist=dict(nets={n:[dict(designator="C1")] for n in ("V","GND")}))
    assert diagnose(x)==dict(checked=[],unknown=["C1"],edits={})


def test_registered_replay():
    cfg=load(HERE/"real_freeze.json")
    real=load(HERE/"real.json")
    assert all(sha(HERE/k)==v for k,v in cfg["code"].items())
    assert sha(HERE/"real_freeze.json")==real["freeze"]
    assert real["all"]["strict"]==load(HERE/"compare.json")["newStrict"]
    assert sum(r["sensitive"] for r in real["inventory"])==28
    native=load(HERE/"native.json")
    assert native["drc"]==[0]*4 and native["originalUnchanged"] and native["rollback"]
    assert not native["releaseReady"] and not native["ercGate"]


def test_review_ports_roundtrip(tmp_path):
    from review_ports import review
    _,raw,key=next((k,b,y) for k,b,y in cases() if k=="h03")
    source=tmp_path/"source.json"
    source.write_bytes(pack(raw))
    dest=tmp_path/"checked"
    r=review(source,dest)
    assert set(r["selected"])==set(key["faults"])
    assert source.read_bytes()==pack(raw) and review(dest/"board.json")["action"]=="clean"
    with pytest.raises(ValueError,match="destination"):
        review(source,dest)
