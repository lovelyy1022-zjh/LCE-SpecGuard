from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))

import pytest
from inspect_pair import review,sol
from test_field_loop import pair,answer


def test_offline_permission_and_binding(tmp_path,pair):
    damaged = dict(pair,brd=pair["brd"].replace(b"4.7k",b"1M"))
    p = tmp_path/"review"
    plan = review(damaged,destination=p)
    assert not plan["copied"] and not p.exists()
    ticket = dict(hash=plan["request"],model=sol.MODEL,answer=answer())
    assert not review(damaged,ticket,p)["copied"]
    with pytest.raises(ValueError):
        review(pair,ticket,p,True)
    assert review(damaged,ticket,p,True)["copied"]
    assert (p/"board.sch").exists() and (p/"board.brd").exists()
    with pytest.raises(FileExistsError):
        review(damaged,ticket,p,True)


def test_nonselected_unknown_is_a_hold(tmp_path,pair):
    damaged = dict(pair,brd=pair["brd"].replace(b"4.7k",b"1M"))
    a = answer()
    a["rules"].pop()
    ticket = dict(hash=review(damaged)["request"],model=sol.MODEL,answer=a)
    result = review(damaged,ticket,tmp_path/"blocked",True)
    assert "unverified branches" in result["pending"] and not result["copied"]
