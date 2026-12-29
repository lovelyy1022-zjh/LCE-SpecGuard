"""Post-trial PARTNO diagnostic. Never imported by the frozen solver or score."""
from argparse import ArgumentParser
from pathlib import Path
import re

import part_evidence as engine
from part_trial import dump, load, mark, patch, read, require, sources, value

op = engine.op
ADDITIONAL = {
    "ERJ3EKF3162V": ("PANASONIC", "R", "0603", 31600, None),
    "ERJ3EKF1022V": ("PANASONIC", "R", "0603", 10200, None),
}


def candidates(pair, extra=False):
    db = dict(engine.catalog())
    if extra:
        db.update(ADDITIONAL)
    _, parts, doc, disputed, index, _ = op.base._parse(pair["sch"], pair["brd"])
    result = {}
    for ref, part in parts.items():
        try:
            if not re.fullmatch(r"[RC]\d+", ref) or not op.dl.joined(part) or op.dl.wires(part) & disputed:
                continue
            nodes = op.base._identity(doc, ref, part, index)
            codes = [{engine.normal(k) for k in op.base._attribute(n, {"PARTNO"})} for n in nodes]
            union = set.union(*codes)
            if len(union) != 1 or not all(codes[:2]):
                continue
            code, = union
            if code not in db:
                continue
            maker, kind, case, q, voltage = db[code]
            if kind != part["kind"] or case != engine.case_id(kind, part["pkg"]):
                continue
            if not op._lands(index, doc, nodes[1], case):
                continue
            if engine.view_order.selector(nodes[0], kind, case) - {q}:
                continue
            for n in nodes:
                for tag in n.findall("attribute"):
                    key = re.sub(r"^(?:ALT|ALTERNATE)|\d+$", "", op._key(tag.get("name", "")))
                    text = tag.get("value", "").strip()
                    if not text:
                        continue
                    if key in op._CODE | {"PARTNO", "MFRPART", "MFGRPN"}:
                        require(engine.normal(text) == code, "conflicting MPN")
                    if key in op._MAKER:
                        require(op._maker(text) == maker, "maker")
                    if key in {"DNP", "DNI", "DNO", "DNS"}:
                        require(text.upper() in {"0", "FALSE", "NO"}, "population")
                    if key in {"PACKAGE", "FOOTPRINT"}:
                        require(engine.case_id(kind, text) == case, "package")
            if voltage and any((op.dl.power(x) or 0) >= voltage for x in op.dl.wires(part)):
                continue
            _, actual = value(pair, ref)
            if actual != q:
                result[ref] = q
        except (ArithmeticError, LookupError, ValueError, TypeError, AttributeError, StopIteration):
            continue
    return result


def replay(root):
    intact = dict(sources(root))
    truth = read(root / "truth.json")
    totals = {}
    for extra, label in [(False, "alias"), (True, "aliasAndAdditionalModels")]:
        stats = dict(controls=0, wrong=0, cases=0, restored=0, recoveredRefs=[])
        refs = set()
        for key, owner in truth["owners"].items():
            if owner != "juchong":
                continue
            pair = load(root / "blind" / key)
            ref = truth["cases"][key][0]
            targets = candidates(pair, extra)
            stats["controls" if ref is None else "cases"] += 1
            if not targets:
                continue
            after = patch(pair, {r: mark(r, q) for r, q in targets.items()})
            if (ref and list(targets) == [ref] and not candidates(after, extra) and
                    value(after, ref)[1] == value(intact[owner], ref)[1] and
                    patch(after, {ref: value(intact[owner], ref)[0]}) == intact[owner]):
                stats["restored"] += 1
                refs.add(ref)
            else:
                stats["wrong"] += 1
        stats["recoveredRefs"] = sorted(refs)
        totals[label] = stats
    return totals


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    results = replay(args.root)
    print(results)
    dump(args.output, results)
