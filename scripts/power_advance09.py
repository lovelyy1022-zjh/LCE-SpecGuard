"""Post-study EAGLE implicit power-pin audit. No edits to the frozen rules or their accepted copies."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"09_agent"/"advance09"))
from advance_batch import obj, save, digest, check, read, stamp, sha, frozen
from advance_repair import confirm, gate, inspect, untouched
from advance09.assembly.bom import load
from passport import anchors


def single(seq):
    item, = seq
    return item


def named(seq, key):
    return single(x for x in seq if x.get("name", "") == key)


def pin(doc, part, element, pad, rail):
    """Require a bijective library mapping, a named rail and no explicit pin override."""
    if not re.fullmatch(r"(?:GND|VCC|VDD|VSS|\+[1-9][0-9]?V[0-9]?)", rail):
        return False
    if part.get("library") != element.get("library") or part.get("library_urn") != element.get("library_urn"):
        return False
    ref = part.attrib["name"]
    if ref != element.get("name") or re.fullmatch(r"[RC]\d+[a-zA-Z]?", ref):
        return False
    sch = doc["sch"]
    lib = named(sch.findall(".//schematic/libraries/library"), part.attrib["library"])
    if part.get("library_urn") and part.get("library_urn") != lib.get("urn"):
        return False
    ds = named(lib.findall("devicesets/deviceset"), part.attrib["deviceset"])
    dev = named(ds.findall("devices/device"), part.get("device", ""))
    if dev.get("package") != element.attrib["package"]:
        return False
    connections = dev.findall("connects/connect")
    link = single(x for x in connections if pad in x.get("pad", "").split())
    g, name = link.attrib["gate"], link.attrib["pin"]
    if link.get("pad") != pad or name != rail or sum(
            x.get("gate") == g and x.get("pin") == name for x in connections) != 1:
        return False
    unit = named(ds.findall("gates/gate"), g)
    symbol = named(lib.findall("symbols/symbol"), unit.attrib["symbol"])
    terminal = named(symbol.findall("pin"), name)
    if terminal.get("direction") != "pwr":
        return False
    if any(n.get("part") == ref and n.get("gate") == g and n.get("pin") == name
           for n in sch.findall(".//pinref")):
        return False
    return any(n.get("name") == rail and any(p.get("part") != ref for p in n.findall(".//pinref"))
               for n in sch.findall(".//sheets/sheet/nets/net"))


def resolve(pair):
    doc = anchors.parse_pair(pair)
    if doc["sch"].find(".//modules/module") is not None:
        raise ValueError("hierarchical design")
    parts, elements, _, expected, actual, _ = anchors.connectivity(anchors.electrical_data(doc))
    extra = []
    for key, contacts in actual.items():
        if key in expected:
            if [n for n, _ in contacts] != [expected[key]]:
                raise ValueError("explicit net dispute")
            continue
        ref, pad = key
        rail, _ = single(contacts)
        check(pin(doc, parts[ref], elements[ref], pad, rail), "unverified pin")
        extra.append((ref, pad, rail))
    return sorted(extra), sorted(set(expected)-set(actual))


def permitted(before, after, raw, audit):
    if (audit["written"] or not audit["preview"] or audit["reasons"] != ["pin disagreement"]
            or set(audit["sites"]) != set(audit["edits"]) or not audit["edits"]
            or not all(t.startswith(("value:", "common:", "open:")) for t in audit["edits"])):
        return False
    try:
        old, absent = resolve(before)
        new, missing = resolve(after)
        if not new or new != old or missing:
            return False
        if {"open:"+r+"."+p for r, p in absent} != {t for t in audit["edits"] if t.startswith("open:")}:
            return False
        bill = load(raw)
        post = inspect(after, bill)
        return (post == audit["final"] and not post["alerts"] and post["holds"] == ["pin disagreement"]
                and set(post["bad"]) == {r for r, p, net in new}
                and not untouched(after, post, bill, audit["edits"]))
    except (ValueError, LookupError, TypeError, AttributeError):
        return False


def recheck(task):
    root, key, request, spec, seals, out = task
    base = root/"trials"/key
    log = obj(base/"C"/"audit.json")
    check(sha((base/"C"/"audit.json").read_bytes().replace(b"\r\n", b"\n")) == seals["C"], "audit drift")
    if log["reasons"] != ["pin disagreement"] or not log["preview"]:
        return False
    pair = read(root/"inbox"/key)
    folder = root/"production"/request["board"]
    raw = (folder/"bom").read_bytes()
    sides = {k: (folder/k).read_bytes() for k in spec["placements"]}
    check(stamp(pair) == request["files"] and stamp(sides) == spec["placements"]
          and sha(raw) == spec["assembly"], "binding drift")
    check(confirm(base, pair, raw, sides) == seals, "decision drift")
    after = read(base/"C"/"preview")
    if not permitted(pair, after, raw, log):
        return False
    copy = gate.snapshot(out/"copies"/key, after)
    check(copy == after and permitted(pair, copy, raw, log), "post-write drift")
    return True


def replay(root, out, workers):
    f = frozen(root)
    lock = obj(root/"locked.json")
    check(lock["inputs"] == digest(root/"freeze.json"), "freeze drift")
    out.mkdir(parents=True)
    (out/"copies").mkdir()
    keys = sorted(f["jobs"])
    tasks = [(root, k, j, f["contracts"][j["board"]], lock["votes"][k], out)
             for k in keys for j in [f["jobs"][k]]]
    code = digest(Path(__file__))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        approved = [k for k, ok in zip(keys, pool.map(recheck, tasks), strict=True) if ok]
    check(code == digest(Path(__file__)), "rule drift")
    save(out/"votes.json", dict(rule=code, lock=digest(root/"locked.json"), extra=approved))
    print("decisions recorded", len(approved), flush=True)


def recount(root, out):
    data = obj(root/"report.json")
    votes = obj(out/"votes.json")
    approved = set(votes["extra"])
    check(votes["rule"] == digest(Path(__file__)) and votes["lock"] == data["lock"]
          and approved <= {r["id"] for r in data["rows"]}, "wrong study")
    results = {}
    for group in ("main", "residual"):
        extra = [r for r in data["rows"] if r["group"] == group and r["id"] in approved]
        for r in extra:
            check(not r["C"]["written"] and read(out/"copies"/r["id"]) ==
                  read(root/"trials"/r["id"]/"C"/"preview"), "preview drift")
        results[group] = dict(extra=len(extra), correct=sum(r["C"]["correct"] for r in extra),
                              boards=sorted({r["board"] for r in extra}))
    record = dict(votes, results=results, postStudy=True)
    if not (out/"report.json").exists():
        save(out/"report.json", record)
    check(obj(out/"report.json") == record, "result drift")
    print(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--recount", action="store_true")
    args = parser.parse_args()
    if not args.recount:
        replay(args.root, args.out, args.workers)
    recount(args.root, args.out)
