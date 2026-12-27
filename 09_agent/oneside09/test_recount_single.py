"""Mutations of the verified ledger must be caught by the public recount."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from recount_single import check


def test_reject_decision_or_cost_drift():
    doc=json.loads((HERE/"report.json").read_bytes())
    check(doc)
    for field in ("proof","blocked","validMask","result","local","receipt","alias","alarm","metric"):
        edited=deepcopy(doc)
        rows=edited["rows"]
        row=next(r for r in rows if r["scan"]["devices"])
        item=row["scan"]["devices"][0]
        if field=="proof":
            item.update(matched=True,proof=False)
        if field=="blocked":
            item["blocked"]=not item["blocked"]
        if field=="validMask":
            item["validMask"]=1
        if field=="result":
            row["C"]["ok"]=not row["C"]["ok"]
        if field=="local":
            row["local"].append("value:FOREIGN")
        if field=="receipt":
            edited["fees"]["calls"]+=1
        if field=="alias":
            alias=next(r for r in rows if r["shared"])
            alias["shared"][next(iter(alias["shared"]))]="not-an-owner"
        if field=="alarm":
            row["B"]["sites"].append("common:FOREIGN")
        if field=="metric":
            edited["summary"]["main"]["C"]["accurate"]+=1
        with pytest.raises(ValueError):
            check(edited)
