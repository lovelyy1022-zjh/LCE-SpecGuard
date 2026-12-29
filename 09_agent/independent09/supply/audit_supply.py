"""Independently audit the on-disk BOM challenge and all bytes outside the selected values."""
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import argparse
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent


def read(p):
    return json.loads(p.read_bytes())


def check(ok, why):
    if not ok:
        raise ValueError(why)


def value(token):
    # These projects use decimal ohms, "4k7" and "1k". Do not reuse the repair parser.
    v = token.upper()
    return Decimal(v.replace("K", ".")) * 1000 if "K" in v else Decimal(v)


def labels(data, kind):
    doc = ET.fromstring(data)
    tag = "part" if kind == "sch" else "element"
    return {el.get("name"): el.get("value") for el in doc.iter(tag)
            if re.fullmatch("R[0-9]+", el.get("name", ""))}


def restore(data, ref, label, kind):
    tag = "part" if kind == "sch" else "element"
    match = re.search(fr'<{tag} name="{ref}"[^>]*?\bvalue="([^"]*)"'.encode(), data)
    return data[:match.start(1)] + label.encode() + data[match.end(1):]


def audit(root, report):
    truth = read(root / "truth.json")
    index = read(root / "lock.json")["inputs"]
    decisions = read(root / "decisions.json")
    check(sha256((root / "decisions.json").read_bytes()).hexdigest() == report["decisionSHA256"],
          "wrong score file")
    check(set(truth) == set(index) == set(decisions), "missing copy")
    results = {}
    for name, b in read(HERE / "sources.json")["boards"].items():
        cases = report["boards"][name]["cases"]
        pristine = {}
        refs = {}
        for kind in ("sch", "brd"):
            entry = b["files"][kind]
            pristine[kind] = (root / b["owner"] / entry["path"]).read_bytes()
            check(sha256(pristine[kind]).hexdigest() == entry["sha256"], "source changed")
            refs[kind] = labels(pristine[kind], kind)
        check(refs["sch"] == refs["brd"], "source resistor mismatch")
        positive = {r for r, label in refs["sch"].items() if label != "DNP" and value(label) > 0}
        check({c["ref"] for c in cases} == positive | {None}, "missing resistor")
        seen = set()
        for key, board in index.items():
            if board != name:
                continue
            r, factor = truth[key]
            check((r, factor) not in seen, "duplicate input")
            seen.add((r, factor))
            d = decisions[key]
            case, = [c for c in cases if c["ref"] == r and c["factor"] == factor]
            out = root / "fixed" / key
            check(d["accepted"] == case["writes"] and bool(d["accepted"]) == out.is_dir(), "output selection")
            check(d["controls"] == {"mismatch": "evidence integrity", "stale": "unbound or stale board"},
                  "control did not fail as expected")
            check(not (root / "fixed" / ("control-" + key)).exists(), "control output")
            for kind in refs:
                filename = "board." + kind
                before = (root / "blind" / key / filename).read_bytes()
                if not r:
                    check(before == pristine[kind] and not out.exists(), "clean copy touched")
                    continue
                base = refs[kind][r]
                changed = labels(before, kind)
                check(value(base) * Decimal(str(factor)) == value(changed[r]), "wrong injection")
                check(restore(before, r, base, kind) == pristine[kind], "other damage")
                if out.exists():
                    raw = (out / filename).read_bytes()
                    check(d["accepted"] == [r] and case["restored"], "wrong selection")
                    check(value(labels(raw, kind)[r]) == value(base), "wrong output")
                    check(restore(raw, r, base, kind) == pristine[kind], "unselected edit")
                else:
                    check(not case["restored"], "missing saved copy")
        check(seen == {(r, factor) for r in positive for factor in (10, 0.1)} | {(None, 1)}, "coverage")
        results[name] = dict(count=len(positive), applied=sum(bool(c["writes"]) for c in cases),
                             blocked=dict(Counter(c["conflict"] for c in cases if c["conflict"])))
    return results


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--report", type=Path, default=HERE / "result.json")
    args = cli.parse_args()
    print(json.dumps(audit(args.root, read(args.report)), indent=2))
