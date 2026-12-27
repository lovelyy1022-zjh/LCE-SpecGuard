"""Recompute reported scores, paired input identities, ancestry and pricing offline."""
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys

import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import recount_release as audit
import view_release


def load(name):
    return json.loads((HERE/name).read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n",b"\n")).hexdigest()


def test_decisions_and_fee_tampering():
    doc=load("report.json")
    audit.check(doc)
    for n,h in doc["rules"]["files"].items():
        assert digest(HERE/n)==h
    assert digest(HERE.parent/"oneside09"/"view_order.py")==doc["source"]["../oneside09/view_order.py"]
    for action in ("cost","group","partial","label","authority","shared","rollup","variant"):
        mutated=deepcopy(doc)
        rows=mutated["rows"]
        if action=="cost":
            mutated["fees"]["usd"]="0.001"
        if action=="group":
            rows[0]["group"]="omitted"
        if action=="partial":
            rows[0]["localHits"]=["not a verified action"]
        if action=="label":
            rows[0]["truth"].extend(["lost:R77","lost:R77"])
        if action=="authority":
            x=rows[0]["C"]
            x.update(written=True,reviewed=False)
        if action=="shared":
            r=next(x for x in rows if x["shared"])
            r["shared"][next(iter(r["shared"]))]="missing"
        if action=="rollup":
            mutated["summary"]["main"]["A"]["fp"]+=1
        if action=="variant":
            rows[0]["B"]["preview"]=not rows[0]["A"]["preview"]
        with pytest.raises(ValueError):
            audit.check(mutated)


def test_offline_dashboard(tmp_path):
    dest=tmp_path/"audit.html"
    view_release.build(HERE/"report.json",dest)
    page=dest.read_text("utf8")
    assert "__PAYLOAD__" not in page and 'id="focus"' in page
    assert "<script src=" not in page and "connect-src 'none'" in page
    assert "file:///" not in page and "chatcmpl-" not in page
    with pytest.raises(FileExistsError):
        view_release.build(HERE/"report.json",dest)


def test_primary_and_constructed_challenges():
    table=load("orders.json")
    assert table["seal"]==load("report.json")["seal"]
    from order_trials import totals
    for key,flag in (("natural",False),("constructed",True)):
        subset=[r for r in table["rows"] if r["synthetic"]==flag]
        assert totals(subset)==table[key]
        for board,ref in {(r["board"],r["ref"]) for r in subset}:
            variants=sorted(r["label"] for r in subset if r["board"]==board and r["ref"]==ref)
            assert variants==["high","low","normal"]+(["stale"] if flag else [])


def test_independent_catalog_and_intervention():
    single=load("positive.json")
    pair=load("intervention.json")
    assert single["decoder"]==digest(HERE.parent/"oneside09"/"view_order.py")
    for doc in (single,pair):
        for n,v in doc["code"].items():
            assert digest(HERE/n)==v
    keys={r["id"] for r in single["rows"]}
    assert len(keys)==11
    for mode in ("clean","wrong","high","low"):
        rows=[r for r in single["rows"] if r["mode"]==mode or mode=="wrong" and r["ref"]]
        for field in ("eligible","other","found","matched"):
            assert single["summary"][mode][field]==sum(r[field] for r in rows)
    for variant in ("simulated","natural"):
        rows=[r for r in pair["rows"] if r["board"]==variant]
        assert len(rows)==len(keys) and {r["pair"] for r in rows}==keys
        for arm in "ABC":
            assert audit.outcomes(rows,arm)==pair["summary"][variant][arm]
    for key in keys:
        a,b=[r for r in pair["rows"] if r["pair"]==key]
        assert a["truth"]==b["truth"] and a["board"]!=b["board"]
    users={r["id"]:set(r["usage"]) for r in pair["rows"]}
    for r in pair["rows"]:
        assert "mask00" in r["usage"] or "mask00" in r["shared"]
        assert all(stage in users[owner] for stage,owner in r["shared"].items())
    usage=[v for r in pair["rows"] for v in r["usage"].values()]
    f=pair["fees"]
    assert f["calls"]==len(usage)
    for name in ("prompt","completion","cached","reasoning","write"):
        assert f[name]==sum(u[name] for u in usage)
    assert sum(Decimal(r["bill"]) for r in pair["rows"])==Decimal(f["usd"])
    assert Decimal(f["usd"])==Decimal((f["prompt"]-f["cached"]-f["write"])*20+
                         f["cached"]+25*f["write"]+100*f["completion"])/10000000
