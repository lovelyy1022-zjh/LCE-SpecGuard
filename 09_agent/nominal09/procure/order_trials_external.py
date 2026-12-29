"""Reproduce the external BOM supplement with local source copies only."""
from argparse import ArgumentParser
from collections import Counter
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen
import csv
import io
import json
import re
import sys
from xml.etree import ElementTree as ET

import purchase as p


def write(path, obj):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        f.write("\n")
    return p.digest(path.read_bytes())


def read(path):
    return json.loads(path.read_bytes())


def program():
    return {f: p.digest((p.HERE / f).read_bytes().replace(b"\r\n", b"\n"))
            for f in ("purchase.py", "order_trials_external.py", "parts.json", "sources.json")}


def sources(root, fetch=False):
    s = p.asset("sources")
    records = list(s["other"].values())
    for row in s["boards"].values():
        records.extend(row["files"].values())
    for item in records:
        local = root / item["path"]
        if fetch and not local.exists():
            url = f"https://raw.githubusercontent.com/{s['repo']}/{s['revision']}/" + quote(item["path"])
            with urlopen(url, timeout=45) as response:
                blob = response.read(2500000)
            p.require(p.digest(blob) == item["sha256"], "upstream drift")
            local.parent.mkdir(exist_ok=True, parents=True)
            with local.open("xb") as f:
                f.write(blob)
        p.require(p.digest(local.read_bytes()) == item["sha256"], "source changed")
    return {name: {k: (root / row["files"][k]["path"]).read_bytes() for k in ("sch", "brd")}
            for name, row in s["boards"].items()}


def verify_history():
    saved = sys.path[:]
    try:
        sys.path.insert(0, str(p.HERE.parents[1] / "arbscan09"))
        import fresh_arbscan as prior
        history = prior.exclusions()
        known = prior.layouts()
        for row in prior.projects() + read(prior.HERE / "evidence/projects.json"):
            known[row["files"]["brd"]["sha256"]] = row["patterns"]
        manifest = p.asset("sources")
        repo = manifest["repo"]
        p.require(repo.split("/")[0].casefold() not in prior.historical_owners(history), "known owner")
        for b in manifest["boards"].values():
            stem = b["files"]["brd"]["path"][:-4]
            p.require(not (prior.aliases(stem) | prior.aliases(repo)) & history["aliases"], "known design")
            prior.prev.exclude({k: set(v) for k, v in history.items()},
                               dict(repo=repo, stem=stem, commit=manifest["revision"], files=b["files"]))
            p.require(not any(x[k] == b["patterns"][k] for x in known.values()
                              for k in ("layout", "wiring")), "layout or connectivity already seen")
            known[b["files"]["brd"]["sha256"]] = b["patterns"]
    finally:
        sys.path[:] = saved


def canonical(token, ref):
    """Independent grader for the unit spellings in this challenge."""
    label = token.replace(" ", "").lower()
    label = re.sub(r"^(\d+)k(\d+)$", r"\1.\2k", label)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([kpun]?)(?:f)?", label)
    p.require(m is not None, "unexpected value spelling")
    scale = {"": 1, "k": 1000} if ref[0] == "R" else {"p": 1, "n": 1000, "u": 1000000}
    return Decimal(m[1]) * scale[m[2]]


def readings(pair):
    rows = []
    for key, pattern in (("sch", ".//parts/part"), ("brd", ".//elements/element")):
        root = ET.fromstring(pair[key])
        rows.append({x.get("name"): x.get("value") for x in root.findall(pattern)
                     if re.fullmatch("[RC][0-9]+", x.get("name"))})
    p.require(rows[0] == rows[1], "nonidentical original values")
    return rows[0]


def signature(pair):
    return p.digest(pair["sch"] + b"\0" + pair["brd"])


def seal(root, run):
    copies = sources(root)
    run.mkdir()
    inputs, truth = {}, {}
    for name, original in copies.items():
        refs = readings(original)
        for ref in [None] + sorted(refs):
            for scale in ([1] if ref is None else [10, 0.1]):
                pair = original
                if ref:
                    value = canonical(refs[ref], ref) * Decimal(str(scale))
                    tag = format(value.normalize(), "f") + ("p" if ref[0] == "C" else "")
                    pair = p.edit(original, {ref: tag})
                    p.require(canonical(readings(pair)[ref], ref) == value, "wrong fault")
                key = signature(pair)
                folder = run / key
                folder.mkdir()
                for k, data in pair.items():
                    with (folder / ("board." + k)).open("xb") as out:
                        out.write(data)
                inputs[key] = name
                truth[key] = [ref, scale]
    write(run / "lock.json", dict(inputs=inputs, program=program(), truth=write(run / "truth.json", truth)))
    print("sealed", Counter(inputs.values()), flush=True)


def controls(root, board, bundles):
    bundle = bundles[board]
    other = "Lagopus_B" if board == "Lagopus_A" else "Lagopus_A"
    source = p.asset("sources")
    yield "wrongBoard", bundles[other], "board mismatch"
    yield "staleRevision", dict(bundle, revision="previous"), "wrong revision"
    data = bundle["data"]
    rows = list(csv.reader(io.StringIO(data["csv"].decode("utf8"))))
    # Exchange two real references with different MPNs. Preserve quantities and all other fields.
    a, b = next((x, y) for x in rows[1:] for y in rows[1:] if x[0][0] == y[0][0] == "R" and x[1] != y[1])
    a[0], b[0] = b[0], a[0]
    stream = io.StringIO()
    csv.writer(stream, lineterminator="\n").writerows(rows)
    swapped = stream.getvalue().encode()
    p.require(len(p.csv_parts(swapped)) == len(p.csv_parts(data["csv"])), "invalid negative control")
    yield "swappedReferences", dict(bundle, data=dict(data, csv=swapped)), "supply digest mismatch"
    if "assembly" in data:
        stale = (root / source["other"]["older"]["path"]).read_bytes()
        p.require(p.digest(stale) == source["other"]["older"]["sha256"], "obsolete evidence unverified")
        yield "olderAssembly", dict(bundle, data=dict(data, assembly=stale)), "supply digest mismatch"


def solve(root, run):
    lock = read(run / "lock.json")
    p.require(program() == lock["program"], "program drift")
    bundles = {k: p.load_bundle(root, k) for k in p.asset("sources")["boards"]}
    challenges = {b: list(controls(root, b, bundles)) for b in bundles}
    results = {}
    out = run / "candidates"
    out.mkdir()
    for key, board in sorted(lock["inputs"].items()):
        pair = p.read_pair(run / key)
        p.require(key == signature(pair), "changed input")
        selected = p.repair(pair, bundles[board], out / key)
        failed = {}
        for title, modified, reason in challenges[board]:
            path = out / (title + key)
            try:
                p.repair(pair, modified, path)
            except ValueError as exc:
                failed[title] = str(exc)
            p.require(failed.get(title) == reason and not path.exists(), "unsafe control")
        p.require(p.repair(pair, None, out / ("absent-" + key)) == [], "no-evidence action")
        accepted = signature(p.read_pair(out / key)) if selected else None
        results[key] = dict(actions=selected, output=accepted, refusals=failed)
    seal_data = dict(signature=write(run / "decisions.json", results),
                     lock=p.digest((run / "lock.json").read_bytes()))
    write(run / "seal.json", seal_data)
    print("decisions", len(results), flush=True)


def exact(original, result, ref):
    if not ref:
        return False
    for k, tag, path in (("sch", "part", ".//parts/part"), ("brd", "element", ".//elements/element")):
        raw = result[k]
        old = ET.fromstring(original[k]).find(path + f"[@name='{ref}']").get("value")
        actual = ET.fromstring(raw).find(path + f"[@name='{ref}']").get("value")
        if canonical(old, ref) != canonical(actual, ref):
            return False
        section = re.search(fr'<{tag} name="{ref}"[^>]*?\bvalue="([^"]+)"'.encode(), raw)
        if raw[:section.start(1)] + old.encode() + raw[section.end(1):] != original[k]:
            return False
    return True


def grade(root, run, output):
    lock = read(run / "lock.json")
    seal_data = read(run / "seal.json")
    p.require(program() == lock["program"], "program drift")
    for path, stamp in (("truth.json", lock["truth"]), ("decisions.json", seal_data["signature"]),
                        ("lock.json", seal_data["lock"])):
        p.require(p.digest((run / path).read_bytes()) == stamp, "changed records")
    copies = sources(root)
    truth = read(run / "truth.json")
    decisions = read(run / "decisions.json")
    p.require(lock["inputs"].keys() == truth.keys() == decisions.keys(), "missing decisions")
    summary = {}
    for board, original in copies.items():
        cases = []
        for h, name in lock["inputs"].items():
            if board != name:
                continue
            ref, scale = truth[h]
            damaged = p.read_pair(run / h)
            p.require(signature(damaged) == h, "input mutation")
            info = decisions[h]
            dest = run / "candidates" / h
            p.require(bool(info["actions"]) == dest.is_dir(), "missing or unexpected output")
            success = False
            if dest.is_dir():
                pair = p.read_pair(dest)
                proof = read(dest / "verified.json")
                p.require(signature(pair) == info["output"] and proof["board"] == board and
                          proof["artifacts"] == {k: p.digest(v) for k, v in pair.items()}, "candidate drift")
                success = info["actions"] == [ref] and exact(original, pair, ref)
            cases.append(dict(ref=ref, factor=scale, actions=info["actions"], restored=success,
                              refusals=sorted(info["refusals"])))
        bad = [c for c in cases if c["ref"]]
        summary[board] = dict(cases=cases, sites=len(readings(original)), faulty=len(bad),
                              cleanWrites=sum(bool(c["actions"]) for c in cases if not c["ref"]),
                              actions=sum(bool(c["actions"]) for c in cases),
                              correct=sum(c["restored"] for c in cases),
                              controls=Counter(k for c in cases for k in c["refusals"]))
        print(board, {k: v for k, v in summary[board].items() if k != "cases"})
    write(output, dict(program=program(), decisions=seal_data["signature"], calls=0, boards=summary))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=["fetch", "history", "seal", "solve", "grade"])
    cli.add_argument("source", type=Path)
    cli.add_argument("run", type=Path)
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    if args.stage == "fetch":
        print(sorted(sources(args.source, fetch=True)))
    elif args.stage == "history":
        verify_history()
    elif args.stage == "grade":
        grade(args.source, args.run, args.output or args.run / "result.json")
    else:
        {"seal": seal, "solve": solve}[args.stage](args.source, args.run)
