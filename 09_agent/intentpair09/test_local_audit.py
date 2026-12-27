from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_thru import board,damage
from view_audit import inspect
from pair_inputs import read
from joint_scan import gate


def test_local_preview_isolated(tmp_path):
    source=tmp_path/"in"
    copied=tmp_path/"copy"
    data=damage(board())
    gate.snapshot(source,data)
    result=inspect(source,preview=copied,nominal=4700)
    assert result["previewWritten"] and result["approval"]=="manual"
    assert read(source)==data
    ref=result["proposal"]["ref"]
    second=inspect(source,copied,["lost:"+ref])
    assert second["audit"]==result["previewAudit"]
    assert second["audit"]["measured"]==1
    with pytest.raises(ValueError):
        inspect(source,preview=copied,nominal=4700)
    with pytest.raises(ValueError):
        inspect(source,copied,[])
    with pytest.raises(ValueError):
        inspect(source,preview=tmp_path/"unknown",nominal=float("nan"))
    assert read(source)==data
