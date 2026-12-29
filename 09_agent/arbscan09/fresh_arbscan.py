"""Recheck arbscan09 EAGLE sources, historic exclusions and the pre-existing code decoder."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "82bd463561e8e574870e4175e7c75afe2b3e027a4a2478e5e5257907e62e4d1f"
saved = sys.path[:]
try:
    root = HERE.parent / "independent09"
    sys.path.insert(0, str(root))
    spec = spec_from_file_location("arbscan_history", root / "publish_exclusions.py")
    history_source = module_from_spec(spec)
    spec.loader.exec_module(history_source)
finally:
    sys.path[:] = saved
base = history_source.main
extra, last, check, digest = base.extra, base.last, base.check, base.digest
prev, KINDS, LICENSES = base.prev, base.KINDS, base.LICENSES
aliases, raw_file, classes = base.aliases, base.raw_file, base.classes
historical_owners, license_id = base.historical_owners, base.license_id
manufacturer_info, patterns = base.manufacturer_info, base.patterns
structure = base.structure

RANK = ("templateFree", "orderEligible", "passiveMPN", "orderAny", "noPeer",
        "strictPeer", "noClass", "freeThrough", "through", "mpnRefs")


def history():
    return history_source.exclusions()


# Signatures on the exact three source revisions in independent09/supply/sources.json.
SUPPLY = {
    "2703f7dab3e5e4de33fda331c54f8a79a654c0b5f615b020d3e42f791a17593b": {
        "layout": "1f0fe97777f9eb8497414aceb5e98fc79ea8990a39ac73707e59a189b4c0e596",
        "wiring": "ebabf0fb80042f1687efc3f52605cfe90a42f51f8ddc04dfb82d6a3e7be8079d"
    },
    "9ab1ebcbfba8d6745f0d304f47e5982bb74470bd3b511e814a6fa8573aafaf78": {
        "layout": "43a0326adde7c7096e46f53a21809c29866a622a44ac50e9440f60c885d119f6",
        "wiring": "d6302a8ad35f1d8baa2ae0196c474b38b2465c44c4871b453301b92f5d809c41"
    },
    "b1513147bd9adf41d2d5cd0356ea33847d51dcbe839987a1630e221831df0d14": {
        "layout": "a2d441fcd61fce0c7c08186a608ef8455370ea1a6ee5c7849854c7fd365acb15",
        "wiring": "1991eb706e5517b8d942995782ec6867dd509d6d9089fd99011a2428e262769c"
    }
}


def layouts():
    past = history_source.layouts()
    check(len(past) == 164, "prior layouts")
    originals = history_source.read_asset("sources")["boards"].values()
    check(set(SUPPLY) == {r["files"]["brd"]["sha256"] for r in originals},
          "prior supply signatures")
    check(not set(past).intersection(SUPPLY), "prior supply overlap")
    past.update({key: value.copy() for key, value in SUPPLY.items()})
    return past


def order(row):
    return tuple(-min(row[k], 4) for k in RANK) + (
        digest(("arbscan09-v1/" + row["repo"]).encode()),)


def select(used, candidates):
    owners = historical_owners(used)
    known = layouts()
    rows = []
    for r in sorted((item for item in candidates if not item.get("reason")), key=order):
        owner = r["repo"].split("/")[0].lower()
        marks = aliases(r["repo"]) | aliases(r["stem"])
        if owner in owners or marks & used["aliases"]:
            continue
        if any(x[k] == r["patterns"][k] for x in known.values() for k in ("layout", "wiring")):
            continue
        try:
            prev.exclude(used, r)
        except ValueError:
            continue
        owners.add(owner)
        used["aliases"].update(marks)
        known[r["files"]["brd"]["sha256"]] = r["patterns"]
        rows.append(r)
        if len(rows) == 12:
            break
    check(len(rows) == 12, "not enough independent projects")
    return rows


def exclusions():
    """For later cohorts, include all attempted archives, even unsuccessful ones."""
    data = extra.checked(MANIFEST, PIN)
    screen = data["selection"]
    used = extra.extend(history(), screen["candidates"], screen["inventory"])
    check(extra.stamp(used) == screen["exclusionSHA256"], "cumulative exclusion drift")
    return used


def projects():
    source = extra.checked(MANIFEST, PIN)
    used = history()
    check(extra.stamp(used) == source["history"]["exclusionSHA256"], "prior exclusion drift")
    screen = source["selection"]
    check(extra.canonical(screen) == source["selectionSHA256"], "selection drift")
    pool = screen["candidates"]
    check(len({entry["repo"].lower() for entry in pool}) == len(pool) == screen["checked"],
          "missing or duplicate archives")
    owners = historical_owners(used)
    check(all(r["repo"].lower().split("/")[0] not in owners for r in pool), "historical owner")
    check(screen["method"] == "arbscan09-v1", "selection method")
    check(not {r["repo"].casefold() for r in pool}.intersection(used["repositories"]),
          "prior repository")
    selected = select(used, pool)
    rows = source["projects"]
    for i, (row, item) in enumerate(zip(rows, selected, strict=True), 1):
        check(all(row[k] == item[k] for k in ("repo", "commit", "stem", "files", "patterns")),
              "wrong selection")
        check(all(item[k] == row["structure"][k] for k in RANK), "changed priority")
        check(row["id"] == f"p{i:02}" and row["public"] is True and row["fork"] is False,
              "invalid project ID")
        check(re.fullmatch(r"[a-f0-9]{40}", row["commit"]), "unpinned commit")
        check(row["license"]["id"] in LICENSES, "invalid license")
        check(set(row["files"]) == set(KINDS), "missing EAGLE file")
        for k in ("readme", "notice", *KINDS):
            info = row["files"][k] if k in KINDS else row["license"][k]
            url = prev.reference(row["repo"], row["commit"], info["path"], b"")["url"]
            check(url == info["url"] and re.fullmatch(r"[a-f0-9]{64}", info["sha256"]), "bad URL")
            if k in KINDS:
                check(info["path"] == row["stem"] + "." + k, "wrong EAGLE stem")
                check(screen["inventory"][row["repo"].lower()][info["path"]] == info["sha256"],
                      "file inventory drift")
    return rows


def verify(row, pair):
    check(set(pair) == set(KINDS) and
          all(digest(pair[k]) == row["files"][k]["sha256"] for k in KINDS), "changed EAGLE file")
    check(patterns(pair["brd"]) == row["patterns"], "physical signature changed")
    check(structure(pair) == row["structure"], "structure changed")


def read_pairs(folder):
    result = {}
    for row in projects():
        target = Path(folder) / row["id"]
        pair = {k: (target / ("board." + k)).read_bytes() for k in KINDS}
        verify(row, pair)
        result[row["id"]] = pair
    return result


def fetch(folder):
    for row in projects():
        def read(ref):
            raw = raw_file(row["repo"], row["commit"], ref["path"])
            check(digest(raw) == ref["sha256"], "changed upstream file")
            return raw
        lic = row["license"]
        check(license_id(row["repo"], read(lic["readme"]), read(lic["notice"])) == lic["id"],
              "license changed")
        pair = {k: read(row["files"][k]) for k in KINDS}
        verify(row, pair)
        prev.store(folder, row, pair)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    p = ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("folder", type=Path)
    p.add_argument("--fetch", action="store_true")
    args = p.parse_args()
    print("verified EAGLE pairs", len((fetch if args.fetch else read_pairs)(args.folder)))
