"""Validate the published aggregate, no EDA access needed."""
from pathlib import Path
import json
import re


def reduce_rows(payload):
    def require(ok):
        if not ok:
            raise ValueError("invalid offline evidence")

    def valid_digest(x):
        return re.fullmatch(r"[0-9a-f]{64}", x)

    require(payload["scope"] == "offline native object snapshots only")
    require(payload["nativeWrites"] == payload["editorSessions"] == payload["modelCalls"] == 0)
    require(payload["productionRelease"] is False)
    data = payload["projects"]
    require(set(data) == {"pins1", "pins3", "pins4"})
    require(len({p["source"] for p in data.values()}) == len(data))
    totals = dict(boards=len(data), cases=0, pins=0, values=0, distinctPins=0, rollbacks=0)
    for name, board in data.items():
        require(valid_digest(board["source"]) and board["untouchedBaseline"])
        rows = board["samples"]
        require(len({x["input"] for x in rows}) == len(rows) == board["snapshots"])
        require(len({x["restored"] for x in rows}) == 1)
        require(0 < board["distinctPins"] <= min(board["pads"], 3*len(rows)))
        totals["distinctPins"] += board["distinctPins"]
        for row in rows:
            require(valid_digest(row["input"]) and valid_digest(row["restored"]))
            require(row["input"] != row["restored"] and row["pins"] == 3)
            require(0 <= row["values"] <= 2 and (not row["values"] or name == "pins4"))
            require(row["omissionRejected"] and row["unselectedRejected"] and row["checkpointStable"])
            totals["cases"] += 1
            totals["pins"] += row["pins"]
            totals["values"] += row["values"]
            totals["rollbacks"] += 2
    return totals


def object_counts():
    totals = reduce_rows(json.loads(Path(__file__).with_name("objects.json").read_bytes()))
    assert totals["boards"] == 3 and totals["cases"] == 15 and totals["pins"] == 45
    return totals


def test_object_counts():
    object_counts()


if __name__ == "__main__":
    print(object_counts())
