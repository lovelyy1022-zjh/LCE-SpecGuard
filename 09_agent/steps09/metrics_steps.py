"""Public, standard-library analysis of paired outcomes, with the board as resampling unit."""
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
ARMS = ("old","new")
DEFECTS = ("missing_pullup","bad_resistor","missing_decoupling")


def read(file):
    return json.loads(file.read_bytes())


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def validate(result):
    freeze = read(HERE/"freeze.json")
    keys = read(HERE/"key.json")
    check(sha(HERE/"freeze.json") == result["freeze"] and sha(HERE/"key.json") == freeze["key"], "lock")
    check(result["executed"] is False and result["ready"] is False, "not a development review")
    check(result["boards"].keys() == keys.keys() == freeze["boards"].keys(), "board set")
    tasks, defects = Counter(), Counter()
    for name, board in result["boards"].items():
        check(sha(HERE/"boards"/(name+".json")) == freeze["boards"][name]["hash"], "input")
        check(len(board["items"]) == len(keys[name]), "omitted item")
        check(set(board["timings"]) == set(ARMS), "missing arm")
        for arm, rec in board["timings"].items():
            check(type(rec["calls"]) is int and 0 <= rec["calls"] <= freeze["budget"][arm], "budget")
            check(type(rec["failures"]) is int and rec["failures"] >= 0, "failures")
            check(type(rec["finalized"]) is bool and not (rec["finalized"] and rec["failures"]), "completion")
            check(math.isfinite(rec["seconds"]) and rec["seconds"] >= 0, "duration")
        for i,(row,key) in enumerate(zip(board["items"],keys[name],strict=True)):
            check(row["index"] == i and row["task"] == key["task"], "item")
            check(row["defect"] is (key["verdict"] in DEFECTS), "fault status")
            tasks[row["task"]] += 1
            if row["defect"]:
                defects[key["verdict"]] += 1
            for arm in ARMS:
                a = row[arm]
                check(all(type(a[k]) is bool for k in ("pin","verdict","correct","confirmed","detected","pending")),
                      "non-boolean outcome")
                check(a["count"] is None or type(a["count"]) is bool, "count status")
                if arm == "old" and key["task"] == "power":
                    check(a["count"] is None, "old power has no count")
                expected = a["pin"] and a["verdict"] and (key["task"] == "power" or a["count"] is True)
                check(a["correct"] == expected, "inconsistent score")
                check(not a["confirmed"] or not a["pending"], "pending confirmation")
                check(a["detected"] == (a["confirmed"] and row["defect"] and a["correct"]), "incorrect recall")
                if arm == "new":
                    check(not a["confirmed"] or a["count"] is True, "wrong count confirmed")
    check(tasks == freeze["tasks"] and defects == freeze["defects"], "scope")
    return keys


def comparison(items, field):
    before, after = ([r[k][field] for r in items] for k in ARMS)
    gained = sum(b and not a for a,b in zip(before,after))
    lost = sum(a and not b for a,b in zip(before,after))
    n = len(before)
    return dict(n=n, old=sum(before), new=sum(after), gained=gained, lost=lost,
                deltaPP=round(100*(gained-lost)/n,2) if n else None)


def interval(boards, field, draws=10000):
    # Always draw whole paired boards, including boards that carry no defects.
    rng = random.Random(42)
    data = []
    for b in boards:
        rows = [r for r in b["items"] if field=="correct" or r["defect"]]
        data.append((len(rows),sum(r["new"][field]-r["old"][field] for r in rows)))
    samples = []
    for _ in range(draws):
        group = rng.choices(data,k=len(data))
        n = sum(p[0] for p in group)
        if n:
            samples.append(100*sum(p[1] for p in group)/n)
    samples.sort()
    return [round(samples[int((len(samples)-1)*p)],2) for p in (0.025,0.975)] if samples else []


def breakdown(rows):
    faults = [r for r in rows if r["defect"]]
    normal = [r for r in rows if not r["defect"]]
    scored = [r for r in rows if r["task"] == "bus"]
    return dict(accuracy=comparison(rows,"correct"), recall=comparison(faults,"detected"),
                normal=comparison(normal,"correct"), pin=comparison(rows,"pin"),
                verdict=comparison(rows,"verdict"),
                count=comparison(scored,"count") if scored and all(
                    r[a]["count"] is not None for a in ARMS for r in scored) else None,
                newCountCorrect=sum(r["new"]["count"] is True for r in rows),
                newStrict=sum(r["new"]["correct"] and r["new"]["count"] is True for r in rows),
                withoutPin={a:sum(r[a]["verdict"] and (r["task"]=="power" or r[a]["count"] is True)
                                  for r in rows) for a in ARMS},
                pending={a:sum(r[a]["pending"] for r in rows) for a in ARMS},
                falseConfirmations={a:sum(r[a]["confirmed"] and not r[a]["detected"] for r in rows)
                                    for a in ARMS})


def summarize(result):
    keys = validate(result)
    boards = [result["boards"][k] for k in sorted(keys)]
    rows = [r for b in boards for r in b["items"]]
    groups = {"all":breakdown(rows)}
    for task in ("bus","power"):
        groups[task] = breakdown([r for r in rows if r["task"] == task])
    faults = {v:comparison([r for name, b in result["boards"].items() for r in b["items"]
                            if keys[name][r["index"]]["verdict"]==v],"detected") for v in DEFECTS}
    timing = {a:{k:round(sum(b["timings"][a][k] for b in boards),2)
                 for k in ("calls","seconds","failures","finalized")} for a in ARMS}
    deltas = [sum(r["new"]["correct"]-r["old"]["correct"] for r in b["items"]) for b in boards]
    return dict(groups=groups, defectHits=faults, callsByArm=timing, wallSeconds=result["seconds"],
                improved=sum(x>0 for x in deltas), tied=deltas.count(0), worse=sum(x<0 for x in deltas),
                bootstrap95PP={f:interval(boards,f) for f in ("correct","detected")})


if __name__ == "__main__":
    result = read(Path(sys.argv[1]) if len(sys.argv)>1 else HERE/"paired.json")
    print(json.dumps(summarize(result),indent=2))
