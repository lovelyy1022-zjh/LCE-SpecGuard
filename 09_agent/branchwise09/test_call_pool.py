"""Exercise ownership and recovery with temporary fake receipts only."""
import sys
from pathlib import Path
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import call_pool as cp


@pytest.fixture
def calls(tmp_path,monkeypatch):
    charged=[]
    keys=["0"*24,"1"*24,"2"*24]
    def fake(path,raw,enabled):
        if not path.exists():
            assert enabled
            path.parent.mkdir(exist_ok=True)
            path.with_suffix(".started").write_text(cp.sha(raw),"ascii")
            path.write_bytes(b"receipt"+raw)
            charged.append(path)
        assert path.with_suffix(".started").read_text("ascii")==cp.sha(raw)
        assert path.read_bytes()==b"receipt"+raw
        return {"usage":{"n":1}}
    monkeypatch.setattr(cp,"one",fake)
    monkeypatch.setattr(cp,"verify",lambda root: keys)
    monkeypatch.setattr(cp.sol,"cost",lambda records: len(records))
    monkeypatch.setattr(cp.time,"time",lambda: 10**10)
    from branch_inputs import save
    for i,k in enumerate(keys):
        folder=tmp_path/"working"/k
        folder.mkdir(parents=True)
        body=b"same" if i!=2 else b"different"
        payload={}
        for stage in ("probe","masked"):
            (folder/stage).write_bytes(body)
            payload[stage]={"digest":cp.sha(body)}
        save(folder/"staged.json",{"requests":payload})
    return tmp_path,keys,charged


def test_share_only_byte_equal_same_stage(calls):
    root,keys,paid=calls
    cp.dispatch(root,False,6)
    assert len(paid)==4
    assert len(list(root.glob("*-receipts/*.shared")))==2
    assert cp.check_shared(root,"probe",keys[1],b"same")==keys[0]
    assert cp.check_shared(root,"probe",keys[2],b"different") is None
    cp.dispatch(root,False,6)
    assert len(paid)==4


@pytest.mark.parametrize("suffix",[".shared",".started",".json"])
def test_decline_altered_reference(calls,suffix):
    root,keys,paid=calls
    cp.dispatch(root,False,6)
    (root/"probe-receipts"/(keys[1]+suffix)).write_bytes(b"modified")
    with pytest.raises((ValueError,RuntimeError,AssertionError)):
        cp.dispatch(root,False,6)
    assert len(paid)==4


def test_unconfirmed_marker_never_auto_retry(calls):
    root,keys,paid=calls
    folder=root/"probe-receipts"
    folder.mkdir()
    (folder/(keys[0]+".started")).write_bytes(b"unknown")
    with pytest.raises((ValueError,RuntimeError,AssertionError)):
        cp.dispatch(root,False,6)
    assert not paid
