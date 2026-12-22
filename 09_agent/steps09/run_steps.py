"""One pass per arm. Inference never opens the key or imports the scorer."""
from pathlib import Path
import sys
import time

from staged import HERE, VERSION, targets, legacy, Local, require, read, write_run
from batch import sha, canonical, manifest
from agent import save

LOCK = HERE/"freeze.json"
BASE = HERE.parents[1]


def sources():
    old = read(HERE.parent/"holdout09/freeze.json")["code"]
    paths = [BASE/p for p in old]
    paths += [HERE/p for p in ("staged.py","fixtures_steps.py","freeze_steps.py","run_steps.py","score_steps.py")]
    return {p.relative_to(BASE).as_posix():sha(p) for p in paths}


def validate(stamp, store):
    require(sha(LOCK) == stamp, "wrong freeze")
    lock = read(LOCK)
    require(lock["code"] == sources() and lock["version"] == VERSION, "implementation drift")
    require((lock["model"],lock["digest"],lock["options"]) ==
            (legacy.EXPECTED_MODEL,legacy.EXPECTED_DIGEST,legacy.OPTIONS), "model drift")
    require(sha(store/"prior.json") == lock["prior"], "history drift")
    for name, board in lock["boards"].items():
        require(sha(HERE/"boards"/(name+".json")) == board["hash"], "board drift")
    return lock


class Once(Local):
    def __init__(self, path, blocked, limit):
        self.blocked, self.limit = blocked, limit
        super().__init__(path)

    def respond(self, request, label):
        require(request["model"] == legacy.EXPECTED_MODEL and request["options"] == legacy.OPTIONS
                and request["think"] is False and request["stream"] is False, "settings drift")
        fp = canonical(request)
        require(fp not in self.blocked and len(self.client.calls) <= self.limit, "duplicate or budget")
        self.blocked.add(fp)
        return super().respond(request, label)


def measure(store, stamp):
    lock = validate(stamp, store)
    blocked = set(read(store/"prior.json"))
    dest = store/"measured"
    require(not (store/"seal.json").exists(), "sealed")
    dest.mkdir()
    start = time.monotonic()
    for name, info in lock["boards"].items():
        path = HERE/"boards"/(name+".json")
        require(sha(path) == info["hash"], "input drift")
        for arm in info["order"]:
            folder = dest/name/arm
            folder.mkdir(parents=True)
            print(name, arm, "start", time.strftime("%H:%M:%S"), flush=True)
            engine = Once(folder, blocked, lock["budget"][arm])
            run = targets(path.read_bytes(), engine, arm)
            write_run(folder, run)
            require(run["readOnly"] and not run["executed"] and not run["proposals"], "unsafe run")
            print(name, arm, "calls", len(run["requests"]), "errors", len(run["failures"]), flush=True)
    validate(stamp, store)
    save(store/"seal.json", dict(freeze=stamp, seconds=time.monotonic()-start, files=manifest(dest)))
    print("seal", sha(store/"seal.json"), flush=True)


if __name__ == "__main__":
    measure(Path(sys.argv[1]), sys.argv[2])
