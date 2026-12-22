"""No scoring imports. Run on one input or all 7 without editor access."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "09_agent"
sys.path.insert(0, str(ROOT.parent/"src"))
from lce_specguard import review07 as engine


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def configuration():
    source = ROOT.parent
    hashes = {p.relative_to(source).as_posix(): sha(p)
              for d in ("src", "scripts", "tests") for p in sorted((source/d).rglob("*.py"))}
    data = dict(model=engine.EXPECTED_MODEL, digest=engine.EXPECTED_DIGEST, options=engine.OPTIONS,
                host="127.0.0.1:11439", think=False, stream=False, timeouts=[engine.TIMEOUT,engine.SECONDS],
                maxNets=engine.LIMIT, repetitions=1, maxActions=1, retries=0,
                system=engine.SYSTEM, checks=engine.CHOICES, specify=engine.SPECIFY,
                feedback=engine.FOLLOWUP, resultSchema=engine.NEXT,
                protocol="protocol and params functions in review07.py, all pins in lexical order",
                tools=["read_context", "get_net_evidence", "propose_fix"], code=hashes)
    data["sha256"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--input", type=Path, help="single read-only input.json")
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True)
    paths = [args.input] if args.input else [
        *sorted((ROOT/"frozen").glob("*/input.json")), *sorted((ROOT/"pairs").glob("*/input.json"))]
    if not args.input and len(paths) != 7:
        raise ValueError("missing cases")
    config = configuration()
    config["inputs"] = {p.parent.name: sha(p) for p in paths}
    engine.dump(out/"freeze.json", config)
    for p in paths:
        if config["sha256"] != configuration()["sha256"] or config["inputs"][p.parent.name] != sha(p):
            raise RuntimeError("batch changed")
        dest = out/p.parent.name
        dest.mkdir()
        src = engine.SnapshotSource(json.loads(p.read_text(encoding="utf8")))
        try:
            rep = engine.review(src, engine.Local(dest), dest)
            print(dest.name, rep["seconds"], rep["finalized"], rep["findings"], rep["failures"], flush=True)
        except Exception as exc:
            engine.dump(dest/"abort.json", {"error": repr(exc)})
            raise


if __name__ == "__main__":
    main()
