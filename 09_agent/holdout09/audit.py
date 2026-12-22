"""Cross-check the graded indicators directly against the local transport envelopes.

Reads a sealed archive only. Emits aggregate counters without prompts, replies or local paths.
"""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from summary import HERE, check, read, sha, validate_public


def unpack(reply, task):
    if not reply:
        return []
    if task == "input":
        return [{k:reply[k+str(i)] for k in ("at","count","verdict")}
                for i in range(1, len(reply)//3+1)]
    if task == "rating":
        return [dict(zip(("at","citation","verdict"), s.split("@"), strict=True)) for s in reply.values()]
    return [reply]


def classify(label, reply, refs):
    candidates = unpack(reply, label["task"])
    valid = label.get("allowed") or [label["at"]]
    anchored = [a for a in candidates if a["at"] in valid]
    if len(anchored) != 1:
        return "missing_or_wrong_pin"
    a = anchored[0]
    if label["task"] == "rating" and refs[a["at"]] != a["citation"]:
        return "bad_citation"
    if a["verdict"] != label["verdict"]:
        if a["verdict"] in {"NA","RATING_UNKNOWN","unknown","evidence_missing"}:
            return "abstained"
        return "wrong_verdict"
    return "wrong_count" if "count" in label and a.get("count") != label["count"] else "correct"


def audit(archive, indicators):
    validate_public(indicators)
    base = archive/"holdout09/private"
    check(sha(base/"seal.json") == indicators["seal"], "seal")
    sealed = read(base/"seal.json")
    check(sealed["freeze"] == indicators["freeze"], "protocol mismatch")
    keys = read(HERE/"key.json")
    totals = defaultdict(Counter)
    phases = Counter()
    preserved = Counter()
    changes = Counter()
    for name, b in indicators["boards"].items():
        folder = base/"measured"/name
        replies, requests = {}, {}
        for p in sorted(folder.glob("[0-9][0-9][0-9]_*.json")):
            check(sha(p) == sealed["files"][name+"/"+p.name], "envelope drift")
            row = read(p)
            if row["label"] == "identity":
                continue
            check(row["status"] == 200, "transport error")
            body = json.loads(row["raw"])
            check(body["done"] is True and body["done_reason"] == "stop", "truncated")
            tag = row["label"]
            check(tag not in requests, "duplicate request")
            msg = row["request"]["messages"][1]["content"]
            check(not any(s in msg for s in ("http://","https://","sourcePath","ground_truth",
                  "thresholdV","answerSource","matched","inputSha256","screen","expectedVerdict",
                  ".json",".md",".py","review.json","case1_","case2_","case3_")), "unexpected prompt field")
            requests[tag] = json.loads(msg)
            replies[tag] = json.loads(body["message"]["content"])
        check(len(replies) == sum(b["phases"].values()), "request count")
        nets = sorted(n["net"] for n in read(HERE/"boards"/(name+".json"))["nets"])
        for label, item in zip(keys[name]["labels"], b["items"], strict=True):
            task = label["task"]
            tag = "N"+str(nets.index(label["net"])+1)+("_rating" if task == "rating" else "")
            again = tag+"_reanswer"
            refs = {x["at"]:x["citation"] for x in requests[tag].get("parts", [])}
            target = again in requests
            if target and task == "input":
                target = label["at"] in {x["supply"] for x in requests[again]["loads"]}
                if not target:
                    preserved["excludedFromFilterRecheck"] += 1
            if target and task == "rating":
                target = label["at"] in {x["at"] for x in requests[again]["parts"]}
                if not target:
                    preserved["excludedFromRatingRecheck"] += 1
            check(target == item["rechecked"], "wrong recheck scope")
            for phase, source in (("first",tag), ("final",again if target else tag)):
                outcome = classify(label, replies.get(source), refs)
                check((outcome == "correct") == item[phase], "raw vs graded disagreement")
                totals[task+"_"+phase][outcome] += 1
                phases[phase] += 1
            if target:
                changes[("correct" if item["first"] else "wrong")+"To"+
                        ("Correct" if item["final"] else "Wrong")] += 1
    return dict(verified=dict(phases), targeted=dict(changes), retained=dict(preserved),
                outcomes={k:dict(v) for k,v in sorted(totals.items())})


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1]), read(Path(sys.argv[2]))), indent=2))
