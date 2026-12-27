"""Safety boundaries, transitive isolation and disk round trips on artificial pairs."""
import json
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import masked_residual as masks
import selective
from single_inputs import packets
from joint_scan import gate
from view_local import inspect,pair
from test_one_proof import schematic,translator,items,attach,raw


def example():
    doc=translator()
    attach(items(doc)[1])
    return doc


def test_one_at_a_time_and_packet_masks():
    doc=example()
    state=raw(doc)
    before=packets(state)
    for item in items(doc):
        item.set("value","1200K")
    assert packets(raw(doc))==before
    assert all(b"RC0603FR" not in payload and b"1200K" not in payload
               for payload in before.values())
    p=selective.prove(state,dict(wide={},trials=[]),[])
    result=masks.evaluate(state,state,[],p,{})
    assert result["scanned"]==2
    assert [a["site"] for a in result["alerts"]]==["common:R1"]
    assert not any(d["validMask"] for d in result["devices"])


def test_local_and_full_proposal(tmp_path):
    original=raw(example())
    src=tmp_path/"in"
    dst=tmp_path/"out"
    gate.snapshot(src,original)
    result=inspect(src,preview=dst)
    json.dumps(result,allow_nan=False)
    assert result["previewWritten"] and result["approval"]=="manual"
    assert result["local"]==result["proposed"]==["common:R1"]
    assert pair(src)==original and pair(dst/"proposed")==pair(dst/"local")
    assert inspect(src,dst/"local",result["local"])["individual"][0]["ok"]
    assert inspect(dst/"local")["proofs"]["R1"]["conflict"] is False
    assert not inspect(dst/"local",preview=tmp_path/"again")["previewWritten"]
    for arg in (dict(preview=dst),dict(preview=src),dict(candidate=dst/"local"),
                dict(candidate=dst/"local",edits=["common:R2"])):
        with pytest.raises(ValueError):
            inspect(src,**arg)
    assert pair(src)==original


def test_shared_signal_closure_and_rail_boundary():
    doc=schematic({"R1":("1K","","A","GND"),"R2":("10K","","B","A"),
                   "R3":("22K","","B","VCC"),"R4":("47K","","VCC","C")},[])
    data=raw(doc)
    old=selective.analyze(data)[1]
    reach=masks.footprints(old)
    assert reach["R3"]=={"R1","R2","R3"} and reach["R4"]=={"R4"}
    proof={r:dict(reason="conflicting part identities") for r in ("R3","R4")}
    notes=masks.isolate(data,data,["value:R1"],proof,dict(alerts=[]))
    assert [n["cleared"] for n in notes]==[False,True]
    hits=[dict(site="common:R4",block=True)]
    assert not masks.isolate(data,data,["value:R1"],proof,dict(alerts=hits))[1]["cleared"]


def test_local_copy_excludes_changed_identity(tmp_path):
    doc=schematic({"R1":("1K","","A","GND"),"R2":("10K","","C","VCC")},[])
    final=raw(doc)
    for r in ("R1","R2"):
        items(doc,r)[1].set("value","47K")
    data=raw(doc)
    ops=["value:R1","value:R2"]
    proof=selective.prove(final,dict(wide={},trials=[]),ops)
    proof["R1"].update(reason="conflicting part identities",block=True)
    judged=selective.check_items(data,final,ops,proof)
    chosen=selective.select_local(data,final,ops,judged,proof,dict(alerts=[]),tmp_path)
    assert chosen==["value:R2"]
    subset=pair(tmp_path/"local")
    assert selective.verified(data,subset,chosen)
    assert selective.analyze(subset)[1]["R1"]==selective.analyze(data)[1]["R1"]


def test_rollback_when_second_proof_fails(tmp_path,monkeypatch):
    data=raw(example())
    prior=dict(wide={},trials=[])
    proof=selective.prove(data,prior,[])
    monkeypatch.setattr(selective,"prove",lambda *_:{})
    after,ops,log,*_=selective.extend(data,data,[],prior,tmp_path,proof)
    assert after==data and not ops and not log[0]["accepted"]
    assert pair(tmp_path/"restored-0")==data
