"""Manual copy entry point never writes the source or promotes previews."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import view_release_copy as tool
from test_order_controls import raw,prepare,SPECS


def test_cli_guards(tmp_path):
    src=tmp_path/"src"
    value=raw(prepare(SPECS[0],1,"1M"))
    tool.gate.snapshot(src,value)
    with pytest.raises(ValueError):
        tool.inspect(src,src)
    with pytest.raises(ValueError):
        tool.inspect(src,src/"results")
    result=tool.inspect(src,tmp_path/"copy")
    assert result["approval"]=="manual" and not result["modelCalled"]
    assert "common:R1" in result["edits"] and "selected" in result["copies"]
    assert tool.pair(src)==value
    new=tool.pair(tmp_path/"copy"/"selected")
    assert new!=value and tool.verified(value,new,result["edits"])
    with pytest.raises(ValueError):
        tool.inspect(src,tmp_path/"copy")
    assert tool.pair(src)==value and tool.pair(tmp_path/"copy"/"selected")==new
