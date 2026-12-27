"""After-seal order-code hypotheses. Never an approval source for the blind solver."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import re

import one_proof as op
from single_inputs import analyze, check
from joint_scan import gate, marked
from selective import verified
from solve_design import pair

ALIASES = {
    "UNIROYALUNIROYALELEC": "UNIROYAL",
    "FHGUANGDONGFENGHUAADVANCEDTECH": "FENGHUA",
    "KYOCERAAVX": "AVX",
}


def decode(kind, maker, code):
    """Return series, imperial size, ohms or pF, marked DC rating if known."""
    if kind == "R" and maker == "UNIROYAL":
        m = re.fullmatch(r"0805W8F([1-9][0-9]{2})([0-4])T5E", code)
        if m:
            return "Uni-Royal W8F", "0805", int(m[1])*10**int(m[2]), None
    if kind == "C" and maker == "FENGHUA" and code == "0805B104K500NT":
        return "Fenghua X7R", "0805", 100000, 50
    if kind == "C" and maker == "AVX":
        m = re.fullmatch(r"TAJA([1-9][0-9])([4-6])[KM](002|004|006|010|016|020|025|035|050)RNJ", code)
        if m:
            voltage = {"002":2.5, "006":6.3}.get(m[3], int(m[3]))
            return "AVX TAJ", "1206", int(m[1])*10**int(m[2]), voltage
    if kind == "R" and maker in {None, "YAGEO"} and code.startswith("RC"):
        rc = op._decode(kind, "YAGEO", code)
        if rc and rc[0] == "Yageo RC":
            return *rc, None
    return None


def package(kind, name, series):
    m = re.fullmatch(r"I([0-9]{4})-M([0-9]{4})-([RCD])", name.upper())
    if not m:
        return op._case(kind, name)
    suffix = "D" if series == "AVX TAJ" else kind
    if m[3] == suffix and m[1] in op._BODY and op._BODY[m[1]][0] == m[2]:
        return m[1]
    return None


def selector(part, kind, case):
    values = op._selected(part, kind, case)
    t = part.get("technology", "")
    # A leading separator is allowed only for a size-bound EAGLE device.
    if t.startswith("-") and part.get("device") == "-I"+case+"-M"+op._BODY[case][0]:
        v = op.rated(t[1:], kind)
        if v and v[0] > 0 and v[1] is None:
            values.add(float(v[0]))
    return values


def hypothesis(ctx, ref):
    _, parts, doc, bad, index, _ = ctx
    p = parts[ref]
    kind = p["kind"]
    if (not op.dl.joined(p) or set(op.dl.wires(p)) & bad
            or re.fullmatch(r"[RC]9[0-9]{4}", ref)):
        return None
    nodes = op.base._identity(doc, ref, p, index)
    keys = [{op._code(x) for x in op.base._attribute(n, op._CODE)} for n in nodes]
    makers = [{ALIASES.get(k, k) for k in map(op._maker, op.base._attribute(n, op._MAKER))}
              for n in nodes]
    codes, vendors = set.union(*keys), set.union(*makers)
    if len(codes) != 1 or len(vendors) > 1 or sum(map(bool, keys[:2])) != 1:
        return None
    side = int(bool(keys[1]))
    if vendors and not makers[side]:
        return None
    family = decode(kind, next(iter(vendors), None), next(iter(codes)))
    if not family:
        return None
    series, case, q, rating = family
    if (case != package(kind, p["pkg"], series) or not op._lands(index, doc, nodes[1], case)
            or selector(nodes[0], kind, case) != {q}):
        return None
    # The two installed values are consulted only after forming a hypothesis.
    observed = op.dl.value(p)
    if observed is None or not all((v := op.dl.rated(p[k], kind)) and v[1] is None
                                   and v[0] == observed for k in ("sch", "pcb")):
        return None
    return dict(series=series, manufacturerPresent=bool(vendors), side=("sch","pcb")[side],
                case=case, q=q, unit="ohm" if kind == "R" else "pF", ratedV=rating,
                checkPolarity=series=="AVX TAJ", discrepancy=observed!=q, approval="manual")


def inspect(state):
    ctx = op.base._parse(state["sch"], state["brd"])
    found = {}
    for ref in sorted(ctx[1]):
        try:
            row = hypothesis(ctx, ref)
        except (LookupError, ValueError, ArithmeticError, TypeError, AttributeError, StopIteration):
            continue
        if row is not None:
            found[ref] = row
    return found


def preview(state, refs):
    before = inspect(state)
    if not refs or len(set(refs)) != len(refs) or not all(before.get(r, {}).get("discrepancy") for r in refs):
        raise ValueError("select each disputed reference once")
    edits = {"common:"+r:marked(Fraction(str(before[r]["q"])), r[0]) for r in refs}
    trial = gate.assemble(analyze(state)[2], edits, None)
    check(verified(state, trial, list(edits)), "undeclared edit or invalid reversal")
    expected = {r:dict(x, discrepancy=False) if r in refs else x for r,x in before.items()}
    check(inspect(trial)==expected, "unstable evidence or marking")
    return trial


def run(source, refs, output):
    if bool(output) != bool(refs):
        raise ValueError("supply both --ref and --preview to make a new copy")
    state = pair(source)
    rows = inspect(state)
    if output:
        check(not output.exists() and not output.is_symlink() and output.parent.is_dir(),
              "new preview directory required")
        trial = preview(state, refs)
        check(pair(source)==state, "input drift")
        output.mkdir()
        check(gate.snapshot(output/"manual", trial)==trial, "preview readback failed")
    return dict(approval="manual", hypotheses=rows, preview=list(refs))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--ref", action="append", default=[])
    cli.add_argument("--preview", type=Path)
    args = cli.parse_args()
    print(json.dumps(run(args.source, args.ref, args.preview), indent=2, allow_nan=False))
