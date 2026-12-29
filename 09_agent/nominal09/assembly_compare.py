"""Local paired BOM experiment. Only the routing and grading stages open a manifest."""
import argparse
from collections import Counter
from fractions import Fraction
import re
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import assembly_adapter
from nominal_inputs import b, check, check_inputs, digest, HERE, obj, save, sha

import nominal_flow
import fresh_nominal
import nominal_check as nominal
import device_limits as dl
from joint_scan import marked
from role_score import restored
from single_run import checked

FILES = ("assembly.md", "assembly_compare.py", "assembly_adapter.py")
ARMS = ("onboard", "assembly")


def verified_manifest(root):
    nominal_flow.confirm(root)
    inputs = check_inputs(root)
    raw = (root/"truth"/"manifest.json").read_bytes()
    check(sha(raw) == inputs["seal"], "changed routing manifest")
    data = json.loads(raw)
    check(set(data["cases"]) == set(inputs["jobs"]), "unpaired routing")
    return data


def origin(row):
    return sha(b._pack([row["files"][side]["sha256"] for side in b._EXT]))


def routing(manifest, projects):
    by_origin = {origin(row): row for row in projects}
    check(len(by_origin) == len(projects) == 12 and
          set(by_origin) == set(manifest["originals"]), "source mismatch")
    selected = {r["id"]: r for r in projects if r.get("assembly")}
    check(len(selected) == 2, "unexpected assembly subset")
    tickets = {}
    tally = Counter()
    for blind, item in manifest["cases"].items():
        row = by_origin[item["origin"]]
        check(re.fullmatch(r"[0-9a-f]{24}", blind) and row["id"] == item["board"], "board mismatch")
        tally[row["id"]] += 1
        if row["id"] in selected:
            tickets[blind] = dict(board=row["id"], commit=row["commit"],
                                  csv=row["assembly"]["sha256"])
    check(len(tally) == 12 and set(tally.values()) == {24} and len(tickets) == 48,
          "incomplete board coverage")
    return tickets, selected


def registration(root, sources):
    tickets, selected = routing(verified_manifest(root), fresh_nominal.projects())
    bills = {code: fresh_nominal.read_assembly(sources, row) for code, row in selected.items()}
    contract = dict(main=digest(root/"locked.json"), files={f: digest(HERE/f) for f in FILES},
                    routes=tickets, arms=list(ARMS))
    return contract, bills


def quantity(text, kind):
    result = dl.rated(text, kind)
    if result and result[1] is None and result[0] > 0:
        return float(result[0])


def pairs(data):
    result = {}
    for ext, xpath in (("sch", "./drawing/schematic/parts/part"),
                       ("brd", "./drawing/board/elements/element")):
        doc = ET.fromstring(data[ext])
        names = {}
        for node in doc.findall(xpath):
            ref = node.get("name")
            check(ref and ref not in names, "ambiguous component")
            names[ref] = node
        result[ext] = doc, names
    return result


def validate(before, after, edits):
    """Undo only authorized value attributes; compare the entire XML structure."""
    check(set(before) == set(after) == {"sch", "brd"}, "missing drawing")
    check(after == (b._serialize(b._parse(after)) if edits else before), "unexpected encoding")
    old, new = pairs(before), pairs(after)
    for ext, (doc, names) in new.items():
        original, parts = old[ext]
        for ref, expected in edits.items():
            check(ref in names and ref in parts, "unpaired component")
            old_value = parts[ref].get("value")
            value = names[ref].get("value")
            check(old_value and value and quantity(value, ref[0]) == expected and
                  quantity(old_value, ref[0]) not in (None, expected), "unverified nominal")
            names[ref].set("value", old_value)
        check(ET.tostring(doc) == ET.tostring(original), "unselected XML changed")


def decide(pair, raw):
    evidence = assembly_adapter.load(raw) if raw is not None else {}
    inspected = nominal.inspect(pair)["rows"]
    drawn = pairs(pair)
    planned = {}
    for ref, row in inspected.items():
        if not re.fullmatch(r"[RC][1-9]\d*", ref):
            continue
        if row["state"] in ("conflict", "unreadable"):
            continue
        current = row["q"]
        nodes = [index.get(ref) for _, index in drawn.values()]
        if current is None or any(n is None or not n.get("value") or
                                  quantity(n.get("value"), ref[0]) != current for n in nodes):
            continue
        internal = row["expected"]
        offer = evidence.get(ref)
        if offer:
            q = offer["q"]
            if internal is not None and q != internal:
                continue
        elif row["supported"]:
            q = internal
        else:
            continue
        if q and q > 0 and q != current:
            planned[ref] = q
    return planned


def solve_pair(before, raw):
    planned = decide(before, raw)
    if not planned:
        return planned, before
    doc = b._parse(before)
    for ext, xpath in (("sch", ".//parts/part"), ("brd", ".//elements/element")):
        for node in doc[ext].findall(xpath):
            ref = node.get("name")
            if ref in planned:
                node.set("value", marked(Fraction(str(planned[ref])), ref[0]))
    after = b._serialize(doc)
    validate(before, after, planned)
    return planned, after


def independent(root, sources, out):
    paths = [p.resolve() for p in (root, sources, out)]
    check(all(a != z and not a.is_relative_to(z)
              for i, a in enumerate(paths) for j, z in enumerate(paths) if i != j),
          "use separate main, source and output folders")


def verify_receipts(root, out, contract):
    receipts = obj(out/"receipts.json")
    check(set(contract["routes"]) == set(receipts), "incomplete decisions")
    for blind, arms in receipts.items():
        before = checked(root, blind)
        check(set(arms) == set(ARMS), "incomplete comparison")
        for name, result in arms.items():
            after = b._seal_read(out/"copies"/blind/name, result["files"])
            validate(before, after, result["edits"])
    return receipts


def seal(out):
    return dict(protocol=sha((out/"protocol.json").read_bytes()),
                receipts=sha((out/"receipts.json").read_bytes()))


def solve(root, sources, out):
    independent(root, sources, out)
    contract, bills = registration(root, sources)
    out.mkdir(parents=True, exist_ok=False)
    save(out/"protocol.json", contract)
    receipts = {}
    for blind, route in sorted(contract["routes"].items()):
        before = checked(root, blind)
        arms = receipts[blind] = {}
        for name, raw in zip(ARMS, (None, bills[route["board"]]), strict=True):
            edits, pair = solve_pair(before, raw)
            folder = out/"copies"/blind/name
            files = b._write_pair(folder, pair)
            arms[name] = dict(files=files, edits=edits)
    save(out/"receipts.json", receipts)
    check(verify_receipts(root, out, contract) == receipts, "changed decisions")
    check(obj(out/"protocol.json") == contract == registration(root, sources)[0],
          "input drift")
    save(out/"sealed.json", seal(out))
    print("sealed", len(receipts), sha((out/"sealed.json").read_bytes()))


def score_case(out, blind, label, arms, original, covered):
    targets = {s[7:] for s in label["sites"] if s.startswith("common:")}
    stats = dict(cases=1, common=len(targets), covered=len(targets & covered),
                 healthy=int(not label["sites"]))
    hits = {}
    for name in ARMS:
        row = arms[name]
        pair = b._seal_read(out/"copies"/blind/name, row["files"])
        written = set(row["edits"])
        good = {ref for ref in written & targets if restored(pair, original, ref)}
        hits[name] = good
        stats.update({name+"Writes": len(written), name+"Hits": len(good),
                      name+"WrongWrites": len(written-good),
                      name+"HealthyWrites": len(written) if not label["sites"] else 0})
    stats.update(gained=len(hits["assembly"]-hits["onboard"]),
                 lost=len(hits["onboard"]-hits["assembly"]))
    return stats


def grade(root, sources, out):
    independent(root, sources, out)
    locked = obj(out/"sealed.json")
    check(locked == seal(out), "unsealed predictions")
    contract, bills = registration(root, sources)
    check(obj(out/"protocol.json") == contract, "changed experimental protocol")
    receipts = verify_receipts(root, out, contract)
    check(locked == seal(out), "receipt drift")
    manifest = verified_manifest(root)
    tally = {group: Counter() for group in ("main", "residual")}
    boards = {code: {g: Counter() for g in tally} for code in bills}
    originals = {}
    covered = {code: set(assembly_adapter.load(raw)) for code, raw in bills.items()}
    for blind, row in contract["routes"].items():
        label = manifest["cases"][blind]
        code = row["board"]
        key = label["origin"]
        if key not in originals:
            raw = b._seal_read(root/"truth"/"originals"/key, manifest["originals"][key])
            originals[key] = b._parse(raw)
        counts = score_case(out, blind, label, receipts[blind], originals[key], covered[code])
        tally[label["group"]].update(counts)
        boards[code][label["group"]].update(counts)
    check(tally["main"]["cases"] == 40 and tally["residual"]["cases"] == 8,
          "unexpected cohort size")
    nominal_flow.confirm(root)
    check(locked == obj(out/"sealed.json") == seal(out), "decision drift")
    report = dict(seal=sha((out/"sealed.json").read_bytes()), apiCalls=0,
                  groups=tally, boards=boards)
    path = out/"summary.json"
    if not path.exists():
        save(path, report)
    check(obj(path) == report, "summary drift")
    print(json.dumps(tally, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("phase", choices=("solve", "grade"))
    for name in ("root", "sources", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    {"solve": solve, "grade": grade}[args.phase](args.root, args.sources, args.out)
