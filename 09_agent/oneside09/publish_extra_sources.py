"""Verify new template-free EAGLE projects independently of the main trial.

    python publish_extra_sources.py artifacts/oneside09/supplement/sources
    python publish_extra_sources.py fresh-folder --fetch
"""
from importlib.util import module_from_spec, spec_from_file_location
import argparse
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "extra_sources.json"
PIN = "bee6f40e6b0719440a3f10b2af3dda07b7b2a4372d1a26c26b43d8d9ad7a7ee8"
spec = spec_from_file_location("oneside_main_sources", HERE / "fresh_single.py")
main = module_from_spec(spec)
spec.loader.exec_module(main)
check, digest, canonical = main.check, main.digest, main.prev.canonical
classes = main.classes


def checked(path, pin):
    record = json.loads(path.read_bytes())
    check(canonical(record) == pin, "source ledger changed")
    return record


def extend(used, rows, inventory):
    """Include all attempted repositories, not only downloaded or selected pairs."""
    check({x["repo"].casefold() for x in rows} == set(inventory), "missing exclusion inventory")
    for item in rows:
        repo = item["repo"].casefold()
        used["repositories"].add(repo)
        if item["commit"]:
            used["revisions"].add(item["commit"])
        main.a.old.remember(used, item["repo"])
        used["aliases"].update(main.aliases(repo))
        for path, h in inventory[repo].items():
            check(path.lower().endswith((".brd", ".sch")) and re.fullmatch("[a-f0-9]{64}", h),
                  "invalid design entry")
            used["files"].add(h)
            main.a.old.remember(used, path[:-4])
            used["aliases"].update(main.aliases(path[:-4]))
    return used


def history(inventory):
    before = checked(main.MANIFEST, main.PIN)
    used = main.history(before["history"]["inventory"])
    return extend(used, before["selection"]["candidates"], inventory)


def stamp(used):
    return canonical({k: sorted(v) for k, v in used.items()})


def exclusions():
    """Return cumulative exclusions for future screening, including failed archives."""
    data = checked(MANIFEST, PIN)
    used = history(data["history"]["inventory"])
    selection = data["selection"]
    extend(used, selection["candidates"], selection["inventory"])
    check(stamp(used) == selection["exclusionSHA256"], "supplementary exclusion drift")
    return used


def layouts():
    before = checked(main.MANIFEST, main.PIN)
    previous = dict(before["history"]["patterns"])
    for r in before["projects"]:
        previous[r["files"]["brd"]["sha256"]] = r["patterns"]
    check(len(previous) == 138, "historical layout coverage")
    return previous


def projects():
    data = checked(MANIFEST, PIN)
    used = history(data["history"]["inventory"])
    check(stamp(used) == data["history"]["exclusionSHA256"], "baseline exclusions changed")
    selection = data["selection"]
    check(canonical(selection) == data["selectionSHA256"], "screening drift")
    attempted = selection["candidates"]
    check(0 < len(attempted) == selection["checked"] <= 200, "unexpected screen size")
    owners = main.historical_owners(used)
    approved = []
    for item in attempted:
        name = item["repo"].lower()
        owner = name.split("/")[0]
        check(re.fullmatch(r"[a-z0-9_.-]+/[a-z0-9_.-]+", name)
              and name not in used["repositories"] and owner not in owners, "repeated owner")
        owners.add(owner)
        if item["reason"] == "included":
            approved.append((item["repo"], item["commit"]))
    rows = data["projects"]
    check(rows and [(r["repo"], r["commit"]) for r in rows] == approved, "selection disagreement")
    known = layouts()
    for i, r in enumerate(rows, 1):
        check(r["id"] == f"p{i:02}" and r["public"] is True and r["fork"] is False, "public board id")
        check(re.fullmatch("[a-f0-9]{40}", r["commit"]), "unfixed revision")
        check(r["license"]["id"] in main.LICENSES, "license recognition")
        marks = main.aliases(r["repo"]) | main.aliases(r["stem"])
        check(not used["aliases"] & marks, "family overlap")
        main.prev.exclude(used, r)
        used["aliases"].update(marks)
        for key in ("layout", "wiring"):
            check(all(prior[key] != r["patterns"][key] for prior in known.values()),
                  "historical board signature")
        known[r["files"]["brd"]["sha256"]] = r["patterns"]
        check(r["structure"]["templateFree"] >= 1 and r["strictSlots"] >= 1, "missing strict target")
        for key in ("readme", "notice", *main.KINDS):
            ref = r["files"][key] if key in main.KINDS else r["license"][key]
            url = main.prev.reference(r["repo"], r["commit"], ref["path"], b"")["url"]
            check(url == ref["url"] and re.fullmatch(r"[0-9a-f]{64}", ref["sha256"]), "invalid pin")
            if key in main.KINDS:
                check(ref["path"] == r["stem"] + "." + key, "wrong file pair")
                check(selection["inventory"][r["repo"].lower()][ref["path"]] == ref["sha256"],
                      "design signature disagreement")
    exclusions()
    return rows


def counts(pair):
    """Supplement accepts 4–56 connected R/C positions and up to 76 connected devices."""
    stats = main.prev.prior.structural(pair)
    check(stats["connectedRefs"] <= 76 and 4 <= stats["rcRefs"] <= 56, "structural size")
    doc = main.prev.blind._parse(pair)
    flags = classes(doc)
    eligible = set(main.prev.blind.eligible(pair))
    check(len(eligible) >= 4, "too few targets")
    saved = sys.path[:]
    try:
        sys.path[:0] = [str(HERE.parent / "field09"), str(HERE.parent)]
        from field_facts import analyze
        stats.update(eligible=len(eligible), passives=len(analyze(pair)[1]))
    finally:
        sys.path[:] = saved
    check(4 <= stats["passives"] <= 56, "passive size")
    for key in ("templateFree", "strictPeer", "noPeer", "noClass", "through", "freeThrough"):
        stats[key] = sum(bool(flags[r][key]) for r in eligible)
    return main.enrich(pair, stats)


def verify(row, pair):
    check(set(pair) == set(main.KINDS) and
          all(digest(pair[k]) == row["files"][k]["sha256"] for k in main.KINDS), "changed EAGLE file")
    check(main.patterns(pair["brd"]) == row["patterns"], "changed physical signature")
    check(counts(pair) == row["structure"], "structure changed")


def read_pairs(folder):
    pairs = {}
    for row in projects():
        target = Path(folder) / row["id"]
        pair = {k: (target / ("board." + k)).read_bytes() for k in main.KINDS}
        verify(row, pair)
        pairs[row["id"]] = pair
    return pairs


def fetch(folder):
    for row in projects():
        def read(ref):
            raw = main.raw_file(row["repo"], row["commit"], ref["path"])
            check(digest(raw) == ref["sha256"], "changed upstream file")
            return raw
        lic = row["license"]
        check(main.license_id(row["repo"], read(lic["readme"]), read(lic["notice"])) == lic["id"],
              "license changed")
        pair = {k: read(row["files"][k]) for k in main.KINDS}
        verify(row, pair)
        main.prev.store(folder, row, pair)
    return read_pairs(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    print("verified supplementary EAGLE pairs", sorted((fetch if args.fetch else read_pairs)(args.folder)))
