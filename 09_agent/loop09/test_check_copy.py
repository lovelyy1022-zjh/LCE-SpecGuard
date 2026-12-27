from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_copy import inspect,gate,pair
from reblind09.test_reblind_equivalence import fixture,raw


def test_protect_sources_and_existing_folders(tmp_path):
    data=raw(fixture())
    home=tmp_path/"original"
    gate.snapshot(home,data)
    result=inspect(home)
    assert result["requiresHumanApproval"]
    with pytest.raises(ValueError):
        inspect(home,preview=home)
    with pytest.raises(ValueError):
        inspect(home,edited=home)
    with pytest.raises(ValueError):
        inspect(home,edited=home,edits=["value:R3"],preview=tmp_path/"blocked")
    assert pair(home)==data and not (tmp_path/"blocked").exists()
