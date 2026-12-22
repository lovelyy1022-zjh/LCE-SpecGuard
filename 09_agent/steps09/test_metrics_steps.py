"""Check scoring and denominators without external data or a model."""
from copy import deepcopy

import pytest

from metrics_steps import HERE, comparison, breakdown, interval, read, validate


def test_regressions_are_charged_to_both_metrics():
    rows = []
    for before, after in [(True,False),(False,True),(False,True),(True,True)]:
        rows.append(dict(defect=True,old=dict(correct=before,detected=before),
                         new=dict(correct=after,detected=after)))
    for k in ("correct","detected"):
        assert comparison(rows,k) == dict(n=4,old=2,new=3,gained=2,lost=1,deltaPP=25.0)
        assert interval([dict(items=rows)],k,100)==[25.0,25.0]


def test_no_recall_from_unconfirmed_power_claim():
    a = dict(pin=True,verdict=True,correct=True,count=None,pending=True,confirmed=False,detected=False)
    rows = [dict(task="power",defect=True,old=a,new=dict(a,count=False))]
    s = breakdown(rows)
    assert s["accuracy"]["new"] == 1
    assert s["newStrict"] == s["recall"]["new"] == 0


def test_pair_integrity():
    data = read(HERE/"paired.json")
    validate(data)
    for key, value in [("task","rating"),("index",9),("defect",None)]:
        broken = deepcopy(data)
        broken["boards"]["s01"]["items"][0][key] = value
        with pytest.raises(ValueError):
            validate(broken)
    for key in ("correct","detected","pin"):
        broken = deepcopy(data)
        reply = broken["boards"]["s01"]["items"][0]["new"]
        reply[key] = 1 if key=="pin" else not reply[key]
        with pytest.raises(ValueError):
            validate(broken)
    broken = deepcopy(data)
    broken["boards"]["s01"]["items"].pop()
    with pytest.raises(ValueError):
        validate(broken)
    broken = deepcopy(data)
    del broken["boards"]["s02"]
    with pytest.raises(ValueError):
        validate(broken)
