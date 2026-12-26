"""Pinned, structure-only EAGLE holdout. All previously inspected archives are excluded."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import json
import re
import sys

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "b003a90b4979430e3eb556117cdaa44b59a99543b6bfd913994d05ca0f9ddc2c"
spec = spec_from_file_location("rescan_previous", HERE.parent / "roles09" / "fresh_roles.py")
roles = module_from_spec(spec)
spec.loader.exec_module(roles)
old, prev = roles.old, roles.prev
check, digest, KINDS = roles.check, roles.digest, roles.KINDS


def previous():
    prior = json.loads(roles.MANIFEST.read_bytes())
    check(prev.canonical(prior) == roles.PIN, "previous pool drift")
    s = prior["selection"]
    return s["candidates"][:s["checked"]], s["candidates"][s["checked"]:]


def history(inventory):
    reviewed, _ = previous()
    used = roles.history(json.loads(roles.MANIFEST.read_bytes())["history"]["inventory"])
    for row in roles.projects():
        prev.exclude(used, row)
    for item in reviewed:
        used["repositories"].add(item["repo"].casefold())
        old.remember(used, item["repo"])
        if "stem" in item:
            old.remember(used, item["stem"])
        if "commit" in item:
            used["revisions"].add(item["commit"])
    check(set(inventory) == {r["commit"] for r in reviewed if "commit" in r}, "archive drift")
    for files in inventory.values():
        for path, sha in files.items():
            old.remember(used, path[:-4])
            used["files"].add(sha)
    return used


def structure(pair):
    """Use the locked scoring strata for sampling. No injected labels, rankings or recalls."""
    stats = roles.structure(pair)
    spec = spec_from_file_location("rescan_strata", HERE.parent / "roles09" / "role_inputs.py")
    module = module_from_spec(spec)
    original = sys.path[:]
    try:
        spec.loader.exec_module(module)
        doc = prev.blind._parse(pair)
        labels = module.classes(doc)
        eligible = prev.blind.eligible(pair)
        for key in ("strictPeer", "noPeer", "noClass"):
            stats[key] = sum(labels[ref][key] for ref in eligible)
    finally:
        sys.path[:] = original
    return stats


def order(entry):
    return tuple(-min(entry[k], 4) for k in ("strictPeer", "noPeer", "noClass"))


def select(used, candidates):
    selected = []
    for r in sorted((c for c in candidates if "reason" not in c), key=order):
        try:
            prev.exclude(used, r)
        except ValueError:
            continue
        selected.append(r)
        if len(selected) == 12:
            break
    check(len(selected) == 12, "expected twelve distinct boards")
    return selected

def projects():
    source = json.loads(MANIFEST.read_bytes())
    check(prev.canonical(source) == PIN, "manifest drift")
    used = history(source["history"]["inventory"])
    exclusion = prev.canonical({k: sorted(v) for k, v in used.items()})
    check(exclusion == source["history"]["exclusionSHA256"], "exclusion drift")
    check(prev.canonical(source["selection"]) == source["selectionSHA256"], "selection drift")
    pool = source["selection"]["candidates"]
    check([x["repo"] for x in pool] == [x["repo"] for x in previous()[1]], "order drift")
    check(source["selection"]["checked"] == len(pool), "incomplete screen")
    order_rows = select(used, pool)
    rows = source["projects"]
    for i, (row, item) in enumerate(zip(rows, order_rows, strict=True), 1):
        check(row["repo"] == item["repo"] and row["commit"] == item["commit"]
              and row["stem"] == item["stem"] and row["files"] == item["files"], "wrong selection")
        check(all(item[k] == row["structure"][k] for k in ("strictPeer", "noPeer", "noClass")),
              "changed priority")
        check(row["id"] == f"p{i:02}" and row["public"] is True and row["fork"] is False,
              "unexpected public project ID")
        check(re.fullmatch("[a-f0-9]{40}", row["commit"]), "unpinned commit")
        check(row["license"]["id"] in {"CC-BY-SA-3.0", "CC-BY-SA-4.0"}, "unexpected license")
        check(set(row["files"]) == set(KINDS), "incomplete design")
        for key in ("readme", "notice", *KINDS):
            ref = row["files"][key] if key in KINDS else row["license"][key]
            url = prev.reference(row["repo"], row["commit"], ref["path"], b"")["url"]
            check(ref["url"] == url and re.fullmatch("[a-f0-9]{64}", ref["sha256"]), "bad link")
            if key in KINDS:
                check(ref["path"] == row["stem"] + "." + key, "wrong EAGLE stem")
    return rows


def verify(row, pair):
    check(set(pair) == set(KINDS) and all(digest(pair[k]) == row["files"][k]["sha256"]
                                          for k in KINDS), "changed EAGLE file")
    check(structure(pair) == row["structure"], "eligibility drift")


def read_pairs(folder):
    """Verify local copies offline, returning {id: {"sch": bytes, "brd": bytes}}."""
    pairs = {}
    for row in projects():
        board = Path(folder) / row["id"]
        pair = {ext: (board / ("board." + ext)).read_bytes() for ext in KINDS}
        verify(row, pair)
        pairs[row["id"]] = pair
    return pairs


def fetch(folder):
    """Rebuild the pinned inputs from public GitHub raw files, without overwriting changes."""
    for row in projects():
        def read(ref):
            data = prev.prior.raw_file(row["repo"], row["commit"], ref["path"])
            check(digest(data) == ref["sha256"], "upstream file changed")
            return data

        lic = row["license"]
        check(old.license_id(row["repo"], read(lic["readme"]), read(lic["notice"])) == lic["id"],
              "license drift")
        pair = {ext: read(row["files"][ext]) for ext in KINDS}
        verify(row, pair)
        prev.store(folder, row, pair)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", action="store_true", help="retrieve the listed public files")
    args = parser.parse_args()
    print("verified EAGLE pairs", len((fetch if args.fetch else read_pairs)(args.folder)))
