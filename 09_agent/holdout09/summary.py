"""Recompute paired changes from the public indicators using only the standard library."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
FAULTS = {"bad_resistor", "missing_pullup", "missing_decoupling",
          "missing_input_capacitor", "LOW_RATING"}
UNKNOWN = {"evidence_missing", "RATING_UNKNOWN"}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(file):
    return json.loads(file.read_bytes())


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def validate_public(result):
    lock = read(HERE/"freeze.json")
    keys = read(HERE/"key.json")
    check(sha(HERE/"freeze.json") == result["freeze"] and sha(HERE/"key.json") == lock["key"], "lock")
    check(set(result["boards"]) == set(lock["boards"]) == set(keys), "board set")
    check(result["ready"] is False, "development evaluation only")
    tasks = Counter()
    for name, b in result["boards"].items():
        meta, key = lock["boards"][name], keys[name]
        check(meta["sha256"] == sha(HERE/"boards"/(name+".json")) == key["sha256"], "input")
        check(not b["executed"] and sum(b["phases"].values()) <= meta["limit"], "budget or execution")
        check(len(b["items"]) == meta["count"] == len(key["labels"]), "denominator")
        for i, (x, expected) in enumerate(zip(b["items"], key["labels"])):
            check(i == x["index"] and x["task"] == expected["task"], "wrong object")
            check(all(type(x[k]) is bool for k in ("first", "final", "defect", "rechecked")), "bad type")
            check(x["defect"] == (expected["verdict"] in FAULTS), "defect status")
            check((x["supported"] is None) == (expected["verdict"] in UNKNOWN), "unknown status")
            check(x["supported"] is None or type(x["supported"]) is bool, "support type")
            check(not x["supported"] or x["final"], "unearned support")
            if b["finalized"]:
                check(x["rechecked"] or x["first"] == x["final"], "untargeted answer changed")
            tasks[x["task"]] += 1
        check(b["injected"] == sum(x["defect"] for x in b["items"]), "defect denominator")
        check(0 <= b["hits"] <= min(b["confirmed"], b["injected"]), "invalid hits")
    check(tasks == lock["tasks"], "wrong task counts")


def stats(rows):
    n = len(rows)
    first = sum(x["first"] for x in rows)
    final = sum(x["final"] for x in rows)
    return dict(n=n, first=first, final=final, deltaPP=round(100*(final-first)/n, 2) if n else None,
                gained=sum(not x["first"] and x["final"] for x in rows),
                lost=sum(x["first"] and not x["final"] for x in rows),
                rechecked=sum(x["rechecked"] for x in rows),
                supported=sum(x["supported"] is True for x in rows))


def board_interval(boards, draws=10000):
    # Resample boards, keeping all items and both turns for each selected board.
    rng = random.Random(42)
    data = [(len(b["items"]), sum(x["final"]-x["first"] for x in b["items"])) for b in boards]
    samples = []
    for _ in range(draws):
        selected = rng.choices(data, k=len(data))
        samples.append(100*sum(d for n,d in selected)/sum(n for n,d in selected))
    samples.sort()
    return [round(samples[int((draws-1)*p)], 2) for p in (0.025,0.975)]


def summarize(result):
    validate_public(result)
    boards = [result["boards"][n] for n in sorted(result["boards"])]
    rows = [x for b in boards for x in b["items"]]
    groups = {task:stats([x for x in rows if x["task"] == task])
              for task in ("input","rating","bus","power")}
    groups.update(all=stats(rows), determinate=stats([x for x in rows if x["supported"] is not None]),
                  unknown=stats([x for x in rows if x["supported"] is None]),
                  defects=stats([x for x in rows if x["defect"]]),
                  normal=stats([x for x in rows if not x["defect"] and x["supported"] is not None]))
    sides = [sum(x["final"]-x["first"] for x in b["items"]) for b in boards]
    phases, durations = Counter(), Counter()
    for b in boards:
        phases.update(b["phases"])
        durations.update(b["secondsByPhase"])
    totals = {k:sum(b[k] for b in boards) for k in (
        "finalized","failures","confirmed","hits","injected","proposals","acceptedPlans","executed")}
    return dict(groups=groups, bootstrap95PP=board_interval(boards), boards=len(boards),
                improved=sum(d>0 for d in sides), worse=sum(d<0 for d in sides), tied=sides.count(0),
                calls=sum(phases.values()), phases=dict(phases), seconds=result["seconds"],
                phaseSeconds={k:round(v,2) for k,v in durations.items()}, **totals)


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv)>1 else HERE/"paired.json"
    print(json.dumps(summarize(read(path)), indent=2))
