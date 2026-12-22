"""Post-run only. Adapt the old whole-net grading interface to per-object turns."""
from review_focus import replay
from focused import require
from score import grade


def grade_replay(raw, folder, key):
    run = replay(raw, folder)
    require(key["sha256"] == run["inputSha256"], "wrong scoring input")
    # grade() reads the entire rating parent from one turn. Supply a transient
    # view of actual answers only. Preserve the recorded partial second verbatim.
    ratings = {}
    for net, rec in run["ratings"].items():
        ratings[net] = dict(rec)
        if rec["triggered"]:
            ratings[net]["second"] = rec["answers"]
    result = grade(key, dict(run, ratings=ratings))
    for row in result["rows"]:
        label = row["expected"]
        if label["task"] == "rating":
            row["answerSource"] = run["ratings"][label["net"]]["answerSource"].get(label["at"])
    return result
