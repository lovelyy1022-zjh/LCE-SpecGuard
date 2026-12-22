"""One-shot loopback measurement. No answer key or scoring import in this process."""
import argparse
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "focused09"))
from focused import Catalog, FocusedReview, VERSION, legacy, require
from review_focus import write
from agent import Local, save
from batch import sha, manifest, canonical

LOCK = HERE / "freeze.json"


def code_hashes():
    files = [PROJECT/"scripts/agent_review.py", HERE/"trial.py", HERE/"grade_trial.py"]
    for d in [PROJECT/"src", HERE.parent/"filter09", HERE.parent/"integrated09", HERE.parent/"focused09"]:
        files.extend(f for f in d.rglob("*.py") if not f.name.startswith("test_"))
    return {p.relative_to(PROJECT).as_posix(): sha(p) for p in sorted(files)}


def validate(lock_hash, store):
    require(sha(LOCK) == lock_hash, "wrong freeze")
    lock = json.loads(LOCK.read_bytes())
    require(lock["code"] == code_hashes(), "code differs from pre-registration")
    require((VERSION, legacy.EXPECTED_MODEL, legacy.EXPECTED_DIGEST, legacy.OPTIONS) ==
            (lock["version"], lock["model"], lock["digest"], lock["options"]), "model configuration")
    require(all(sha(store/f) == h for f,h in lock["materials"].items()), "missing or changed evidence")
    for name, data in lock["boards"].items():
        require(sha(HERE/"boards"/(name+".json")) == data["sha256"], "input drift")
    return lock


class Once(Local):
    def __init__(self, folder, blocked, limit):
        self.blocked, self.limit = blocked, limit
        super().__init__(folder)

    def respond(self, request, label):
        fp = canonical(request)
        require(fp not in self.blocked, "repeated prompt")
        require(len(self.client.calls) <= self.limit, "pre-registered budget")
        require(request["model"] == legacy.EXPECTED_MODEL and request["options"] == legacy.OPTIONS
                and request["think"] is False and request["stream"] is False, "invalid settings")
        self.blocked.add(fp)
        return super().respond(request, label)


def measure(archive, lock_hash):
    store = archive/"integrated09/private"
    lock = validate(lock_hash, store)
    root = archive/"holdout09/private"
    prior = root/"prior.json"
    require(sha(prior) == lock["requestIndex"], "history drift")
    blocked = set(json.loads(prior.read_bytes()))
    out = root/"measured"
    require(not (root/"seal.json").exists(), "sealed")
    out.mkdir(exist_ok=False)
    started = time.time()
    for name, data in lock["boards"].items():
        dest = out/name
        dest.mkdir()
        print(name, "start", time.strftime("%H:%M:%S"), flush=True)
        path = HERE/"boards"/(name+".json")
        require(sha(path) == data["sha256"], "input drift")
        client = Once(dest, blocked, data["limit"])
        result = FocusedReview(path.read_bytes(), client, Catalog(store)).review()
        write(dest, result)
        require(result["readOnly"] and not result["executed"] and not result["executable"], "write")
        print(name, "calls", len(result["requests"]), "failures", len(result["failures"]), flush=True)
        if not result["finalized"]:
            print("incomplete board retained; no retries", flush=True)
    validate(lock_hash, store)
    save(root/"seal.json", dict(freeze=lock_hash, seconds=time.time()-started, files=manifest(out)))
    print("seal", sha(root/"seal.json"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("freeze")
    args = parser.parse_args()
    measure(args.archive, args.freeze)
