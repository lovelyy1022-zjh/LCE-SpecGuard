"""Paired offline trial for graph-local nominal recovery. Refuse to read the key before sealing."""
from argparse import ArgumentParser
from collections import Counter
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote
from urllib.request import urlopen
from xml.etree import ElementTree as ET

import part_evidence as engine

HERE = Path(__file__).resolve().parent
EXPECTED = "015f059ec2dc141311aa0c969bb2d78ac8b15972011f3bd84a96160325b52ea1"
SOURCES = "25bb28a068a2f324fa233f18f819bc9a11ab965533fb8a09444c7fc980230cc8"


def require(condition, why):
    if not condition:
        raise ValueError(why)


def digest(data):
    return sha256(data).hexdigest()


def code(path):
    return digest(path.read_bytes().replace(b"\r\n", b"\n"))


def dump(path, data):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(data, f, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    return digest(path.read_bytes())


def read(path):
    return json.loads(path.read_bytes())


def manifest():
    require(code(HERE / "part_evidence.py") == EXPECTED, "solver drift")
    require(code(HERE / "projects.json") == SOURCES, "source drift")
    return read(HERE / "projects.json")


def sources(root, fetch=False):
    for row in manifest():
        project = row["repo"].split("/")[0]
        folder = root / project
        if fetch:
            folder.mkdir(exist_ok=True, parents=True)
        for entry in row["files"].values():
            f = folder / (entry["path"] if entry["path"] == "hardware/LICENSE" else Path(entry["path"]).name)
            if fetch:
                f.parent.mkdir(exist_ok=True, parents=True)
            if fetch and not f.exists():
                url = f"https://raw.githubusercontent.com/{row['repo']}/{row['commit']}/" + quote(entry["path"])
                with urlopen(url, timeout=35) as response:
                    blob = response.read(7000000)
                require(digest(blob) == entry["sha256"], "unexpected upstream")
                with f.open("xb") as output:
                    output.write(blob)
            require(digest(f.read_bytes()) == entry["sha256"], "changed source")
        yield project, {k: (folder / Path(row["files"][k]["path"]).name).read_bytes() for k in ("sch", "brd")}


def patch(pair, updates):
    result = {}
    for k, tag in (("sch", "part"), ("brd", "element")):
        blob = pair[k]
        for r, text in sorted(updates.items()):
            require(re.fullmatch(r"[RC]\d+", r), "unsupported reference")
            pattern = (fr'(<{tag}\s+name="{r}"[^>]*?\svalue=")[^"]*(")').encode()
            blob, count = re.subn(pattern, lambda m: m[1] + text.encode() + m[2], blob)
            require(count == 1, "ambiguous marking")
        result[k] = blob
    return result


def value(pair, r):
    result = []
    for k, tag in (("sch", ".//parts/part"), ("brd", ".//elements/element")):
        el, = ET.fromstring(pair[k]).findall(tag + f"[@name='{r}']")
        text = el.get("value")
        parsed = engine.op.dl.rated(text, r[0])
        require(parsed and parsed[1] is None, "unsupported marking")
        result.append((text, parsed[0]))
    require(result[0] == result[1], "unpaired marking")
    return result[0]


def mark(r, q):
    # Use native project's exact nominal formatter.
    return engine.view_order.marked(Fraction(str(q)), r[0])


def key(pair):
    return digest(pair["sch"] + b"\0" + pair["brd"])


def load(folder):
    return {k: (folder / ("board." + k)).read_bytes() for k in ("sch", "brd")}


def save(folder, pair):
    folder.mkdir()
    for k, raw in pair.items():
        with (folder / ("board." + k)).open("xb") as f:
            f.write(raw)
    require(load(folder) == pair, "incomplete save")


def freeze(root):
    sys.path.insert(0, str(HERE.parents[1] / "independent09"))
    import publish_exclusions as src
    hist = src.exclusions()
    layouts = src.layouts()
    for board in src.read_asset("sources")["boards"].values():
        layouts[board["files"]["brd"]["sha256"]] = board["patterns"]
    inputs, answers = {}, {}
    originals = dict(sources(root))
    records = []
    for row in manifest():
        owner = row["repo"].split("/")[0]
        require(owner.lower() not in src.main.historical_owners(hist), "known owner")
        require(not ((src.main.aliases(row["repo"]) | src.main.aliases(row["stem"])) &
                     hist["aliases"]), "known alias")
        src.main.prev.exclude({k: set(v) for k, v in hist.items()}, row)
        pair = originals[owner]
        signs = src.main.patterns(pair["brd"])
        require(signs == row["patterns"] and not any(x[k] == signs[k] for x in layouts.values()
                                                     for k in signs), "reused layout")
        layouts[row["files"]["brd"]["sha256"]] = signs
        for ref in [None] + sorted(src.main.prev.blind.eligible(pair)):
            if not ref:
                records.append((owner, ref, 1, pair))
                continue
            _, q = value(pair, ref)
            for ratio in (Fraction(1, 10), Fraction(10)):
                target = Fraction(str(q)) * ratio
                damaged = patch(pair, {ref: mark(ref, target)})
                require(Fraction(str(value(damaged, ref)[1])) == target, "injection precision")
                records.append((owner, ref, float(ratio), damaged))
    folder = root / "blind"
    folder.mkdir()
    for owner, ref, ratio, damaged in records:
        h = key(damaged)
        save(folder / h, damaged)
        inputs[h] = owner
        answers[h] = [ref, ratio]
    print("inputs", Counter(inputs.values()))
    dump(root / "frozen.json", dict(inputs=sorted(inputs), trial=code(Path(__file__)),
                                    truth=dump(root / "truth.json", dict(owners=inputs, cases=answers))))


def lock(root):
    manifest()
    cfg = read(root / "frozen.json")
    require(cfg["trial"] == code(Path(__file__)), "evaluation changed")
    return cfg


def solve(root):
    inputs = lock(root)["inputs"]
    output = root / "out"
    output.mkdir()
    results = {}
    for h in inputs:
        pair = load(root / "blind" / h)
        require(key(pair) == h, "changed copy")
        prior = {r: c["q"] for r, c in engine.op.infer_all(pair).items()
                 if c.get("unique") and c.get("conflict")}
        proposed = engine.recover(pair)
        after = None
        if proposed:
            edits = {r: mark(r, q) for r, q in proposed.items()}
            candidate = patch(pair, edits)
            save(output / h, candidate)
            reopened = load(output / h)
            require(all(engine.verify(reopened, r, q) for r, q in proposed.items()), "evidence failed")
            require(not engine.recover(reopened), "local discrepancy")
            require(patch(reopened, {r: value(pair, r)[0] for r in proposed}) == pair, "inverse")
            after = key(reopened)
        results[h] = dict(prior=prior, proposed=proposed, after=after)
    seal = dump(root / "decisions.json", results)
    dump(root / "sealed.json", dict(seal=seal, config=digest((root / "frozen.json").read_bytes())))
    print("decisions", len(results))


def grade(root, report):
    cfg = lock(root)
    sealed = read(root / "sealed.json")
    for field, path in [(cfg["truth"], "truth.json"), (sealed["seal"], "decisions.json"),
                        (sealed["config"], "frozen.json")]:
        require(digest((root / path).read_bytes()) == field, "sealed data changed")
    truth = read(root / "truth.json")
    decisions = read(root / "decisions.json")
    rows = {}
    pristine = dict(sources(root))
    require(sorted(decisions) == cfg["inputs"] == sorted(truth["cases"]), "missing decisions")
    for h, d in decisions.items():
        owner = truth["owners"][h]
        ref, ratio = truth["cases"][h]
        pair = pristine[owner]
        expected = {ref: float(value(pair, ref)[1])} if ref else {}
        correct = False
        if d["proposed"]:
            recovered = load(root / "out" / h)
            require(key(recovered) == d["after"], "output changed")
            correct = (d["proposed"] == expected and float(value(recovered, ref)[1]) == expected[ref]
                       and patch(recovered, {ref: value(pair, ref)[0]}) == pair)
        rows.setdefault(owner, []).append(dict(ref=ref, ratio=ratio, before=sorted(d["prior"]),
                                               priorExact=bool(ref and d["prior"] == expected),
                                               writes=sorted(d["proposed"]), restored=correct))
    totals = {}
    for owner, cases in rows.items():
        totals[owner] = dict(faults=sum(bool(c["ref"]) for c in cases),
                             prior=sum(c["priorExact"] for c in cases),
                             offered=sum(bool(c["writes"]) for c in cases),
                             normalWrites=sum(bool(c["writes"]) for c in cases if not c["ref"]),
                             recovered=sum(c["restored"] for c in cases))
    dump(report, dict(totals=totals, cases=rows, code=EXPECTED, manifest=SOURCES, trial=cfg["trial"],
                      decisions=sealed["seal"], calls=0))
    print(totals)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("step", choices=["fetch", "freeze", "solve", "grade"])
    cli.add_argument("root", type=Path)
    cli.add_argument("--report", type=Path)
    args = cli.parse_args()
    if args.step == "fetch":
        print(sorted(dict(sources(args.root, fetch=True))))
    elif args.step == "grade":
        grade(args.root, args.report or args.root / "report.json")
    else:
        {"freeze": freeze, "solve": solve}[args.step](args.root)
