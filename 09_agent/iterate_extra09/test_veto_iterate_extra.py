"""Independent checks for conflicted BOM entries and the two recorded development votes."""
from collections import Counter
from pathlib import Path
import json
from hashlib import sha256

import verify_population09 as inventory


def pair(sch, brd):
    return {"sch": ("<eagle><parts>" + "".join('<part name="'+k+'"/>' for k in sch) +
                    "</parts></eagle>").encode(),
            "brd": ("<eagle><elements>" + "".join('<element name="'+k+'"/>' for k in brd) +
                    "</elements></eagle>").encode()}


def test_presence_orthogonal_to_procurement_quality():
    bill = {"C9": dict(dnp=False,conflicts=["multiple_mpn"])}
    for a,b in (([],[]), (["C9"],[]), ([],["C9"]), (["C9"]*2,["C9"])):
        assert inventory.unaccounted(pair(a,b),bill)==["C9"]
    assert not inventory.unaccounted(pair(["C9"],["C9"]),bill)
    bill["C9"]["dnp"]=True
    assert inventory.unaccounted(pair([],[]),bill)==["C9"]
    bill["C9"]["conflicts"]=["not_fitted"]
    assert not inventory.unaccounted(pair([],[]),bill)


def test_final_extra_candidates():
    here = Path(__file__).resolve().parent
    initial=json.loads((here.parent/"iterate09"/"report.json").read_bytes())
    replay=json.loads((here/"replay.json").read_bytes())
    veto=json.loads((here/"veto.json").read_bytes())
    assert veto["lock"]==initial["lock"] and not veto["production"]
    assert veto["rule"]==sha256(inventory.HERE.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    extra={r["id"] for r in replay["changes"] if r["additional"]}
    old={r["id"]:r for r in initial["rows"]}
    ids=[r["id"] for r in veto["candidates"]]
    assert len(ids)==len(set(ids)) and set(ids)==extra|{k for k,v in old.items() if v["C"]["written"]}
    for r in veto["candidates"]:
        original=old[r["id"]]
        assert r["correct"]==original["C"]["correct"] and r["allowed"]==(r["missing"]==0)
        assert r["additional"]==(r["id"] in extra)
    stats=Counter((r["allowed"], r["correct"]) for r in veto["candidates"] if r["group"]=="main")
    assert not stats[(True, False)]
