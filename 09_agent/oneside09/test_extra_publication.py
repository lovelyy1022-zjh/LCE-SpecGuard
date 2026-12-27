"""Independent re-count of additional strict cases and exact receipt amounts."""
import json
from decimal import Decimal
from collections import Counter
from pathlib import Path
import sys
import hashlib

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from recount_single import outcomes


def test_strict_supplement():
    report=json.loads((HERE/"extra.json").read_bytes())
    for n,h in report["code"].items():
        assert hashlib.sha256((HERE/n).read_bytes().replace(b"\r\n",b"\n")).hexdigest()==h
    rows=report["rows"]
    owners={r["id"]:set(r["usage"]) for r in rows}
    assert len(owners)==len(rows)
    sites=Counter()
    controls=set()
    for r in rows:
        if not r["truth"]:
            assert r["kind"]=="clean" and r["board"] not in controls
            controls.add(r["board"])
        else:
            assert r["templateFree"] and r["truth"][0].startswith("lost:")
            sites[r["board"],r["truth"][0],r["kind"]]+=1
        for n,k in r["shared"].items():
            assert n not in r["usage"] and n in owners[k]
        assert "mask00" in r["usage"] or "mask00" in r["shared"]
    assert controls=={b for b,r,k in sites}
    for board,site in {(b,r) for b,r,k in sites}:
        for label in ("lost","lost-value-open","lost-common-open"):
            assert sites[board,site,label]==1
    for group in report["summary"]:
        subset=[r for r in rows if group=="all" or r["kind"]==group]
        for arm in "ABC":
            assert outcomes(subset,arm)==report["summary"][group][arm]
    fees=report["fees"]
    money=sum(Decimal(r["bill"]) for r in rows)
    assert Decimal(fees["usd"])==money
    u=[v for r in rows for v in r["usage"].values()]
    assert fees["calls"]==len(u)
    for name in ("prompt","completion","reasoning","cached","write"):
        assert fees[name]==sum(v[name] for v in u)
    assert money==Decimal((fees["prompt"]-fees["cached"]-fees["write"])*20+
                           fees["completion"]*100+fees["cached"]+fees["write"]*25)/10000000
