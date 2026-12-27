"""Verify the public oneside09 cohort and historical exclusions, offline by default."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "6bead16127478d3e93ec4f4c5957b37a3c8f36253e350754fd0bd38052800de2"
spec = spec_from_file_location("single_previous", HERE.parent / "branchwise09" / "fresh_branch.py")
last = module_from_spec(spec)
spec.loader.exec_module(last)
a, prev, check, digest, KINDS = last.a, last.prev, last.check, last.digest, last.KINDS
clue, aliases, raw_file = last.clue, last.aliases, last.raw_file
LICENSES = last.LICENSES
classes = last.classes
manufacturer_info, enrich = last.manufacturer_info, last.enrich
historical_owners, license_id, structure = last.historical_owners, last.license_id, last.structure
RANK = ("templateFree", "passiveMPN", "mpnRefs", "noPeer", "strictPeer", "noClass",
        "freeThrough", "through", "chipModels")


def history(inventory):
    prior = json.loads(last.MANIFEST.read_bytes())
    check(prev.canonical(prior) == last.PIN, "prior manifest drift")
    used = last.history(prior["history"]["inventory"])
    pool = prior["selection"]["candidates"]
    check(set(inventory) == {r["repo"].casefold() for r in pool}, "archive coverage")
    for item in pool:
        repo = item["repo"].casefold()
        used["repositories"].add(repo)
        if item["commit"]:
            used["revisions"].add(item["commit"])
        used["aliases"].update(aliases(repo))
        a.old.remember(used, item["repo"])
        for path, checksum in inventory[repo].items():
            used["files"].add(checksum)
            a.old.remember(used, path[:-4])
            used["aliases"].update(aliases(path[:-4]))
    return used


def patterns(brd):
    """Compare intact community layouts without board names or reference names."""
    from xml.etree.ElementTree import fromstring
    board = fromstring(brd)
    positions = {el.get("name"): (float(el.get("x")), float(el.get("y")), el.get("package"))
                 for el in board.findall(".//elements/element")}
    left = min(x for x, y, p in positions.values())
    bottom = min(y for x, y, p in positions.values())
    groups = [sorted((positions[p.get("element")][2], p.get("pad"))
                     for p in s.findall("contactref")) for s in board.findall(".//signals/signal")]
    return {"layout": prev.canonical(sorted((round(x - left, 4), round(y - bottom, 4), p)
                                            for x, y, p in positions.values())),
            "wiring": prev.canonical(sorted(x for x in groups if x))}


def check_layouts(used, existing, rows):
    check(len(existing) == 126 and set(existing) <= used["files"], "historical layout coverage")
    for key in ("layout", "wiring"):
        taken = {sig[key] for sig in existing.values()}
        for row in rows:
            sig = row["patterns"][key]
            check(re.fullmatch("[a-f0-9]{64}", sig) and sig not in taken, "repeated " + key)
            taken.add(sig)


def order(row):
    return tuple(-min(row[k], 4) for k in RANK) + (
        digest(("oneside09-v1/" + row["repo"]).encode()),)


def select(used, candidates):
    owners = historical_owners(used)
    rows = []
    for row in sorted((c for c in candidates if "reason" not in c), key=order):
        owner = row["repo"].casefold().split("/")[0]
        marks = aliases(row["repo"]) | aliases(row["stem"])
        if owner in owners or marks & used["aliases"]:
            continue
        try:
            prev.exclude(used, row)
        except ValueError:
            continue
        owners.add(owner)
        used["aliases"].update(marks)
        rows.append(row)
        if len(rows) == 12:
            break
    check(len(rows) == 12, "twelve independent repositories required")
    return rows


def projects():
    source = json.loads(MANIFEST.read_bytes())
    check(prev.canonical(source) == PIN, "manifest drift")
    used = history(source["history"]["inventory"])
    exclusion = prev.canonical({k: sorted(v) for k, v in used.items()})
    check(exclusion == source["history"]["exclusionSHA256"], "exclusion drift")
    check(prev.canonical(source["selection"]) == source["selectionSHA256"], "selection drift")
    pool = source["selection"]["candidates"]
    check(len({r["repo"].casefold() for r in pool}) == len(pool), "duplicate repository")
    check(source["selection"]["checked"] == len(pool), "incomplete screen")
    check_layouts(used, source["history"]["patterns"], source["projects"])
    order_rows = select(used, pool)
    rows = source["projects"]
    for i, (row, item) in enumerate(zip(rows, order_rows, strict=True), 1):
        check(row["repo"] == item["repo"] and row["commit"] == item["commit"]
              and row["stem"] == item["stem"] and row["files"] == item["files"], "wrong selection")
        check(all(item[k] == row["structure"][k] for k in RANK),
              "changed priority")
        check(row["id"] == f"p{i:02}" and row["public"] is True and row["fork"] is False,
              "unexpected public project ID")
        check(re.fullmatch("[a-f0-9]{40}", row["commit"]), "unpinned commit")
        check(row["license"]["id"] in LICENSES, "unexpected license")
        check(set(row["files"]) == set(KINDS), "incomplete design")
        for key in ("readme", "notice", *KINDS):
            ref = row["files"][key] if key in KINDS else row["license"][key]
            url = prev.reference(row["repo"], row["commit"], ref["path"], b"")["url"]
            check(ref["url"] == url and re.fullmatch("[a-f0-9]{64}", ref["sha256"]), "bad link")
            if key in KINDS:
                check(ref["path"] == row["stem"] + "." + key, "wrong EAGLE stem")
    return rows


def verify(row, pair):
    check(set(pair) == set(KINDS) and
          all(digest(pair[k]) == row["files"][k]["sha256"] for k in KINDS), "changed EAGLE file")
    check(patterns(pair["brd"]) == row["patterns"], "physical signature changed")
    check(structure(pair) == row["structure"], "eligibility drift")


def read_pairs(folder):
    pairs = {}
    for row in projects():
        target = Path(folder) / row["id"]
        pair = {ext: (target / ("board." + ext)).read_bytes() for ext in KINDS}
        verify(row, pair)
        pairs[row["id"]] = pair
    return pairs


def fetch(folder):
    for row in projects():
        def read(ref):
            blob = raw_file(row["repo"], row["commit"], ref["path"])
            check(digest(blob) == ref["sha256"], "upstream file changed")
            return blob
        lic = row["license"]
        check(license_id(row["repo"], read(lic["readme"]), read(lic["notice"])) == lic["id"],
              "license drift")
        pair = {ext: read(row["files"][ext]) for ext in KINDS}
        verify(row, pair)
        prev.store(folder, row, pair)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    print("verified EAGLE pairs", len((fetch if args.fetch else read_pairs)(args.folder)))




