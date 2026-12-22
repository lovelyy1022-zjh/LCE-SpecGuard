"""One fixed local batch. This module never loads sealed.json or a scoring module."""
import argparse
import hashlib
import json
import time
from pathlib import Path
from collections import Counter

from agent import ROOT, HERE, Review, Local, VERSION, legacy, digest, save, require, write_run
from filter_paths import validate
from materials import PRIVATE, FAMILY, SAMSUNG

LOCK = HERE / "freeze.json"
OUT = HERE / "measured"
IDS = [f"h{i:02d}" for i in range(1,13)]


def sha(path):
    return digest(path.read_bytes())


def canonical(obj):
    return digest(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode())


def signature(snapshot):
    # Invariant to reference designators, net names and ordering. Reject collisions.
    roles = {}
    graph = {}
    for n in snapshot["nets"]:
        graph["n"+n["net"]] = []
    for c in snapshot["components"]:
        vertex = "c"+c["designator"]
        graph[vertex] = []
        roles[vertex] = canonical(sorted((str(p.get("pinName")), bool(p["net"])) for p in c["pins"]))
        for p in c["pins"]:
            if p["net"]:
                wire = "n"+p["net"]
                graph[wire].append((vertex, str(p["pinName"])))
                graph[vertex].append((wire, str(p["pinName"])))
    colors = {v: roles.get(v, "net") for v in graph}
    for _ in range(5):
        colors = {v:canonical([colors[v],sorted((k, colors[w]) for w,k in edges)])
                  for v,edges in graph.items()}
    return canonical(sorted(colors.values()))


def previous():
    hashes = set()
    paths = [ROOT/"evidence09"/name for name in ("formal","formal_R1","formal_R2")]
    paths.append(ROOT/"history09/development")
    for path in paths:
        for f in path.glob("*/[0-9][0-9][0-9]_*.json"):
            request = json.loads(f.read_bytes()).get("request")
            if request:
                hashes.add(canonical(request))
    for f in (ROOT/"fix_R2/evidence/revised2").glob("*/review.json"):
        for rec in json.loads(f.read_bytes())["requests"]:
            hashes.add(canonical(rec["request"]))
    require(len(hashes) > 300, "historical request index incomplete")
    return sorted(hashes)


def files():
    paths = list(HERE.glob("*.py")) + [ROOT/"filter09/filter_paths.py", ROOT/"work/scripts/agent_review.py"]
    for src in [ROOT/"work/src",ROOT/"fix_R1/patch/work/src",ROOT/"fix_R2/patch/work/src"]:
        paths += list(src.rglob("*.py")) + list(src.rglob("*.json"))
    return {p.relative_to(ROOT).as_posix():sha(p) for p in sorted(paths)}


def freeze(commitment):
    require(not LOCK.exists() and not OUT.exists(), "one batch only")
    idx = ROOT/"fix_R1/patch/work/scripts/inputs09r1.json"
    require(sha(idx) == "b9bee3d8839c26d4580f93b13e730a945ae6d1137eb01ebbdb84e1a648cac9d4", "index")
    old = json.loads(idx.read_bytes())
    require(all(sha(ROOT/p)==v for p,v in old.items()), "inputs changed")
    signatures = {signature(json.loads((ROOT/p).read_bytes())) for p in old}
    signatures.add(signature(json.loads((ROOT/"filter09/two_returns.json").read_bytes())))
    bench = {}
    for name in IDS:
        raw = (HERE/"bench"/(name+".json")).read_bytes()
        data = json.loads(raw)
        view = validate(data)
        sig = signature(data)
        require(sig not in signatures and digest(raw) not in old.values(), "reused topology "+name)
        signatures.add(sig)
        bench[name] = dict(sha256=digest(raw), signature=sig, nets=len(view.nets),
                           chatLimit=min(257, len(view.nets)*7))
    sources = {f: s for f,s,*_ in list(SAMSUNG.values())+[FAMILY]}
    require(all(sha(PRIVATE/f)==s for f,s in sources.items()), "source material")
    data = dict(version=VERSION, code=files(), sources=sources, inputs=bench, scoringKey=commitment,
                model=legacy.EXPECTED_MODEL, digest=legacy.EXPECTED_DIGEST, options=legacy.OPTIONS,
                think=False, retries=0, timeout=legacy.TIMEOUT, boardTimeout=legacy.SECONDS,
                previous=previous(), protocol="one net answer; input mismatch -> pin lookup and one repeat; "
                "R2 conflicts -> one clarify and one repeat; unsupported rating claim -> one lookup and repeat; "
                "confirmed pullup/decoupling -> one action and optional parameters",
                scoring="first / final / supported; per supply or capacitor; unknown kept pending; "
                "no retry, omitted rows fail, no automatic execution; extra findings separately")
    save(LOCK,data)
    print("lock",sha(LOCK),len(data["code"]),len(data["previous"]),sum(v["chatLimit"] for v in bench.values()))


def verify(expected):
    require(sha(LOCK)==expected,"freeze changed")
    lock = json.loads(LOCK.read_bytes())
    require(lock["code"]==files() and list(lock["inputs"])==IDS, "source changed")
    require(all(sha(PRIVATE/f)==s for f,s in lock["sources"].items()), "document changed")
    for name,row in lock["inputs"].items():
        require(sha(HERE/"bench"/(name+".json"))==row["sha256"], "input changed")
    return lock


class Once(Local):
    def __init__(self, folder, blocked, limit):
        self.blocked = blocked
        self.limit = limit
        super().__init__(folder)

    def respond(self, req, label):
        require(len(self.client.calls)<=self.limit, "case budget")
        fingerprint = canonical(req)
        require(fingerprint not in self.blocked, "request reuse")
        self.blocked.add(fingerprint)
        return super().respond(req,label)


def manifest(folder):
    return {p.relative_to(folder).as_posix():sha(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def measure(expected):
    lock = verify(expected)
    OUT.mkdir()
    blocked = set(lock["previous"])
    for name,row in lock["inputs"].items():
        path = OUT/name
        path.mkdir()
        raw = (HERE/"bench"/(name+".json")).read_bytes()
        require(digest(raw)==row["sha256"], "input mismatch")
        print(name, "start", time.strftime("%H:%M:%S"), flush=True)
        client = Once(path, blocked, row["chatLimit"])
        result = Review(raw,client).review()
        write_run(path,result)
        print(name, len(result["requests"]), "requests", len(result["failures"]), "errors", flush=True)
    verify(expected)
    save(HERE/"sealed_run.json",dict(lock=expected, records=manifest(OUT)))
    print("record seal",sha(HERE/"sealed_run.json"))


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["freeze","measure"])
    p.add_argument("hash")
    a=p.parse_args()
    (freeze if a.mode=="freeze" else measure)(a.hash)
