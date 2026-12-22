"""Offline trigger audit. Reuse only identical, sealed first requests. Never invent second answers."""
from pathlib import Path
import sys

from focused import BASE, FocusedReview, VERSION, legacy, require, proto
from agent import save
from batch import verify, manifest, sha
from run import read, reconstruct

SEAL = "c33ce3e1734a84f018b25ace2252d94c3de3494904b11ee080fcd3d98c9af8d1"
STOP = "offline: no response to a new request"


class FirstOnly:
    mode = "historical-first-only"

    def __init__(self, original):
        self.first = {r["label"]: r for r in original["requests"] if r["phase"] in ("first", "rating")}
        self.stopped = []

    def respond(self, req, label):
        if label.endswith("_reanswer"):
            self.stopped.append(label)
            raise ValueError(STOP)
        record = self.first.pop(label)
        proto.guard(req, record["request"])
        return record["raw"]


def audit():
    seal = BASE / "sealed_run.json"
    require(sha(seal) == SEAL, "untrusted historical records")
    evidence = read(seal)
    require(manifest(BASE / "measured") == evidence["records"], "changed historical records")
    lock = verify(evidence["lock"])
    result = dict(version=VERSION, mode=FirstOnly.mode, historicalSeal=SEAL, ready=False,
                  liveCalls=0, matchedFirst=0, followupsWithheld=0, cases={})
    for name in lock["inputs"]:
        raw = (BASE / "bench" / (name + ".json")).read_bytes()
        original = reconstruct(raw, BASE / "measured" / name)
        client = FirstOnly(original)
        result["matchedFirst"] += len(client.first)
        run = FocusedReview(raw, client).review()
        require(not client.first and not run["executed"] and not run["proposals"], "unmatched first")
        require(len(client.stopped) == len(run["failures"]) and
                all(f["error"] == repr(ValueError(STOP)) for f in run["failures"]), "unexpected failure")
        result["followupsWithheld"] += len(client.stopped)
        case = dict(inputSha256=run["inputSha256"], withheld=client.stopped, triggers=[], retained=[])
        result["cases"][name] = case
        for t in run["tools"]:
            rc = t.get("recheck")
            if rc:
                case["triggers"].append(dict(parent=t["id"], net=t["net"],
                    task="filter" if "targets" in rc else legacy.classify(t["facts"]),
                    targets=rc.get("targets", [t["net"]])))
                case["retained"].extend(t.get("final", []))
            rec = run["ratings"].get(t["net"])
            if rec and rec["triggered"]:
                case["triggers"].append(dict(parent=rec["parent"], net=t["net"],
                                               task="rating", targets=rec["conflicts"]))
        require([x["parent"] + "_reanswer" for x in case["triggers"]] == client.stopped, "trigger log")
    return result


if __name__ == "__main__":
    data = audit()
    save(Path(sys.argv[1]), data)
    print(data["matchedFirst"], "first answers;", data["followupsWithheld"], "followups withheld")
