"""Offline unknown-location synchronized-value challenge, separate from whole-board trial."""
from collections import Counter
import argparse
import html
import json
from pathlib import Path
import re
import sys
from urllib.request import urlopen
from xml.etree import ElementTree as ET

import supply_scan as scan

HERE = Path(__file__).resolve().parent
BEFORE = HERE.parents[1] / "release09"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def write(path, value):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(value, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        f.write("\n")
    return scan.hash_bytes(path.read_bytes())


def read(path):
    return json.loads(path.read_bytes())


def program():
    return {name: scan.hash_bytes((HERE / name).read_bytes().replace(b"\r\n", b"\n"))
            for name in ("supply_scan.py", "supply_trials.py", "panasonic.json", "sources.json")}


def source(root, fetch=False):
    doc = scan.read_asset("sources")
    for name, b in doc["boards"].items():
        fields = dict(b["files"])
        if name == "gateway":
            fields.update(doc["shared"])
        for item in fields.values():
            f = root / b["owner"] / item["path"]
            if fetch and not f.exists():
                repo = b.get("repo", doc["repo"])
                url = f"https://raw.githubusercontent.com/{repo}/{b['revision']}/{item['path']}"
                with urlopen(url, timeout=35) as reply:
                    payload = reply.read(4000000)
                require(scan.hash_bytes(payload) == item["sha256"], "upstream changed")
                f.parent.mkdir(parents=True, exist_ok=True)
                with f.open("xb") as handle:
                    handle.write(payload)
            require(scan.hash_bytes(f.read_bytes()) == item["sha256"], "source digest")


def verify_history():
    sys.path.insert(0, str(BEFORE))
    import publish_positive_sources as p
    doc = scan.read_asset("sources")
    hist = p.exclusions()
    known = p.layouts()
    for prev in p.projects():
        known[prev["files"]["brd"]["sha256"]] = prev["patterns"]
    for name, b in doc["boards"].items():
        repo = b.get("repo", doc["repo"])
        stem = b["files"]["brd"]["path"][:-4]
        require(repo.split("/")[0].casefold() not in p.main.historical_owners(hist), "owner")
        require(not ((p.main.aliases(repo) | p.main.aliases(stem)) & hist["aliases"]), "alias")
        require(not any(x[k] == b["patterns"][k] for x in known.values()
                        for k in ("layout", "wiring")), "duplicate layout or wiring")
        p.main.prev.exclude({k: set(v) for k, v in hist.items()},
                            dict(repo=repo, stem=stem, commit=b["revision"], files=b["files"]))
        known[b["files"]["brd"]["sha256"]] = b["patterns"]


def verify_catalog(root, fetch=False):
    for mpn, item in scan.read_asset("panasonic").items():
        page = root / (mpn + ".html")
        url = f"https://industrial.panasonic.com/ww/products/pt/{item['group']}-chip-resistors/models/{mpn}"
        if fetch and not page.exists():
            with urlopen(url, timeout=30) as reply:
                data = reply.read(600000)
            with page.open("xb") as f:
                f.write(data)
        t = " ".join(html.unescape(re.sub("<[^>]+>", " ", page.read_text("utf8"))).split())
        match = re.search(r"Power Rating \(W\) ([\d.]+) Chip Size .{0,60}?EIA:(\d+)\) "
                          r"Resistance Values \(Ω\) ([\d.]+) Resistance Tolerance \(%\) ([\d.]+)", t)
        require(match and mpn in t and [float(match[1]), match[2], float(match[3]), float(match[4])] ==
                [item[k] for k in ("power", "package", "ohms", "tol")], "manufacturer facts")


def pair(path):
    return {k: (path / ("board." + k)).read_bytes() for k in ("sch", "brd")}


def original(root, b):
    return {k: (root / b["owner"] / b["files"][k]["path"]).read_bytes() for k in ("sch", "brd")}


def signature(p):
    return scan.hash_bytes(p["sch"] + b"\0" + p["brd"])


def freeze(root):
    source(root)
    verify_catalog(root)
    verify_history()
    meta = scan.read_asset("sources")
    blind = root / "blind"
    blind.mkdir()
    answers = {}
    inputs = {}
    for name, b in meta["boards"].items():
        p = original(root, b)
        require(scan.structure(p) == b["structure"], "shape mismatch")
        parts, els, _ = scan.index(p)
        # Every populated-looking positive resistor, no filtering by model or alignment.
        eligible = {r: scan.ohms(x.get("value", "")) for r, x in parts.items()
                    if re.fullmatch(r"R\d+", r) and r in els and x.get("value") == els[r].get("value")
                    and (scan.ohms(x.get("value", "")) or 0) > 0}
        for ref in [None] + sorted(eligible):
            for factor in ((1,) if ref is None else (10, 0.1)):
                if ref is None:
                    faulty = p
                else:
                    value = eligible[ref] * scan.Decimal(str(factor))
                    faulty = scan.update(p, {ref: format(value, "f")})
                key = signature(faulty)
                folder = blind / key
                folder.mkdir()
                for k, payload in faulty.items():
                    with (folder / ("board." + k)).open("xb") as f:
                        f.write(payload)
                inputs[key] = name
                answers[key] = [ref, factor]
    write(root / "lock.json", dict(program=program(), truth=write(root / "truth.json", answers), inputs=inputs))
    print("sealed", Counter(inputs.values()))


def load_lock(root):
    lock = read(root / "lock.json")
    require(program() == lock["program"], "program drift")
    return lock


def solve(root):
    sys.path.insert(0, str(BEFORE.parent / "oneside09"))
    import view_order
    lock = load_lock(root)
    boards = scan.read_asset("sources")["boards"]
    results = {}
    output = root / "fixed"
    output.mkdir()
    for key, name in sorted(lock["inputs"].items()):
        p = pair(root / "blind" / key)
        require(signature(p) == key, "input changed")
        bundle = scan.load_bundle(root / boards[name]["owner"], name)
        old = {r: x["q"] for r, x in view_order.inspect(p).items() if x["discrepancy"]}
        actions = scan.inspect(p, bundle)
        accepted = scan.repair(p, bundle, output / key)
        require(not scan.inspect(p), "unexpected claim without evidence")
        controls = {}
        for reason, altered in [("stale", dict(bundle, revision="other")),
                                ("mismatch", dict(bundle, bom=bundle["bom"] + b"extra"))]:
            try:
                scan.repair(p, altered, output / ("control-" + key))
            except ValueError as e:
                controls[reason] = str(e)
            require(reason in controls and not (output / ("control-" + key)).exists(), "unsafe control")
        results[key] = dict(old=old, conflicts={r: x["reason"] for r, x in actions.items()
                                               if x["state"] == "conflict"},
                            accepted=accepted, controls=controls,
                            reopened=signature(pair(output / key)) if accepted else None)
    digest = write(root / "decisions.json", results)
    write(root / "decisions.lock", {"hash": digest, "inputs": scan.hash_bytes((root / "lock.json").read_bytes())})
    print("decisions", len(results))


def equivalent(ref, first, actual):
    # Independent grader parses the full pair again and canonicalizes only the injected fields.
    for k, path in (("brd", ".//elements/element"), ("sch", ".//parts/part")):
        orig, out = ET.fromstring(first[k]), ET.fromstring(actual[k])
        left, right = (node.find(path + f"[@name='{ref}']") for node in (orig, out))
        token = left.attrib["value"].lower()
        if "k" in token:
            token = str(scan.Decimal(token.replace("k", ".")) * 1000)
        if scan.Decimal(token) != scan.Decimal(right.attrib["value"]):
            return False
        right.set("value", left.attrib["value"])
        if ET.tostring(orig) != ET.tostring(out):
            return False
    return True


def grade(root, destination):
    source(root)
    lock = load_lock(root)
    seal = read(root / "decisions.lock")
    for key, path in [("hash", "decisions.json"), ("inputs", "lock.json")]:
        require(scan.hash_bytes((root / path).read_bytes()) == seal[key], "decisions drift")
    require(scan.hash_bytes((root / "truth.json").read_bytes()) == lock["truth"], "truth drift")
    before = read(root / "truth.json")
    decisions = read(root / "decisions.json")
    require(before.keys() == decisions.keys() == lock["inputs"].keys(), "incomplete cohort")
    boards = scan.read_asset("sources")["boards"]
    report = {}
    for name, b in boards.items():
        intact = original(root, b)
        parts = scan.index(intact)[0]
        cases = []
        for key, decision in decisions.items():
            if lock["inputs"][key] != name:
                continue
            ref, factor = before[key]
            accepted = decision["accepted"]
            prior = decision["old"]
            ok = False
            if accepted:
                fixed = root / "fixed" / key
                result = pair(fixed)
                require(signature(result) == decision["reopened"] and
                        read(fixed / "verified.json") == {k: scan.hash_bytes(raw) for k, raw in result.items()},
                        "repair drift")
                ok = bool(ref and accepted == [ref] and equivalent(ref, intact, result))
            old_hit = bool(ref and ref in prior and
                           scan.Decimal(str(prior[ref])) == scan.ohms(parts[ref].get("value")))
            cases.append(dict(ref=ref, factor=factor, restored=ok, oldHit=old_hit, prior=sorted(prior),
                              writes=accepted, conflict=decision["conflicts"].get(ref)))
        bad = [c for c in cases if c["ref"]]
        report[name] = dict(cases=cases, original=len(cases) - len(bad),
                            normalWrites=sum(bool(c["writes"]) for c in cases if not c["ref"]),
                            errors=len(bad), oldHit=sum(c["oldHit"] for c in bad),
                            restored=sum(c["restored"] for c in bad),
                            wrong=sum(bool(c["writes"]) and not c["restored"] for c in bad),
                            blocks=Counter(c["conflict"] or "other" for c in bad if not c["writes"]))
    write(destination, dict(boards=report, program=lock["program"], cases=len(before),
                            decisionSHA256=seal["hash"], staleBlocked=len(before),
                            changedBOMBlocked=len(before), apiCalls=0))
    for name, s in report.items():
        print(name, {k: v for k, v in s.items() if k != "cases"})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=["fetch", "freeze", "solve", "grade"])
    cli.add_argument("root", type=Path)
    cli.add_argument("--report", type=Path)
    options = cli.parse_args()
    if options.stage == "fetch":
        source(options.root, fetch=True)
        verify_catalog(options.root, fetch=True)
    elif options.stage == "grade":
        grade(options.root, options.report or options.root / "result.json")
    else:
        {"freeze": freeze, "solve": solve}[options.stage](options.root)
