from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
MAIN = HERE.parent/"proof09"


def data(file):
    return json.loads(file.read_bytes())


def digest(path):
    return sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def test_independent_gate_receipts():
    study = data(MAIN/"report.json")
    replay = data(HERE/"replay.json")
    assert replay["parent"] == study["lock"]
    assert all(digest(HERE/path) == value for path,value in replay["version"].items())
    cases = {row["id"]: row for row in study["rows"]}
    assert len(replay["rows"]) == len(cases) == 288
    assert {row["id"] for row in replay["rows"]} == cases.keys()
    tally = Counter()
    for row in replay["rows"]:
        prior = cases[row["id"]]["C"]
        assert prior["written"] == row["prior"] and prior["correct"] == row["correct"]
        assert not row["allow"] or (prior["offered"] and not row["holds"])
        if row["group"] == "main":
            tally["ok"] += row["allow"] and row["correct"]
            tally["wrong"] += row["allow"] and not row["correct"]
            tally["held"] += not row["allow"] and row["correct"]
            tally["lifted"] += not row["prior"] and row["allow"]
    assert tally == dict(ok=77,wrong=0,held=10,lifted=25)


def test_omissions_checked_against_every_wrong_release():
    study = data(MAIN/"report.json")
    diag = data(HERE/"pose-errors.json")
    assert diag["script"] == digest(HERE/"diagnose_pose.py")
    assert diag["lock"] == study["lock"] and diag["labels"] == study["labels"]
    wrong = {r["id"] for r in study["rows"] if r["C"]["written"] and not r["C"]["ok"]}
    assert len(wrong) == 26 and {r["id"] for r in diag["checks"]} == wrong
    assert sum(len(r["tried"]) for r in diag["checks"]) == 124
    assert all(len(r["restored"])==1 and r["restored"][0] in r["tried"] for r in diag["checks"])
