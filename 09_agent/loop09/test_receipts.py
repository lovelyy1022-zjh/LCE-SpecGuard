"""No API, no private data. Check both rejected and accepted public decisions."""
from pathlib import Path
from copy import deepcopy
import json
import sys

import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from recount import check
from review_risk import review
from reblind09.test_reblind_equivalence import fixture,raw


def test_verify_and_corrupt():
    data=json.loads((HERE/"report.json").read_bytes())
    assert check(data)["independentSites"]==12
    row=data["rows"][0]
    cost=row["bill"]
    row["bill"]="900"
    with pytest.raises(ValueError,match="case bill"):
        check(data)
    row["bill"]=cost
    data["rows"].append(deepcopy(row))
    with pytest.raises(ValueError,match="case count"):
        check(data)


def test_sync_capacitance_warning_only():
    src=fixture()
    before=raw(src)
    assert review(before,before)==[]
    src["brd"].find(".//element").set("value","10uF")
    assert "inferred capacitor" not in review(before,raw(src))
    src["sch"].find(".//part").set("value","10uF")
    assert "inferred capacitor" in review(before,raw(src))
