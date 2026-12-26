"""Frozen public operating09 EAGLE sample. No network access when reading existing pairs."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "869a28790e0f78d3c070c2c07288fa08583b1de93373141130dbd63743bdca49"
spec = spec_from_file_location("operating_previous", HERE.parent / "inverse09" / "fresh_inverse.py")
old = module_from_spec(spec)
spec.loader.exec_module(old)
prev = old.prev
check, digest, KINDS = old.check, old.digest, old.KINDS


def history(inventory):
    """Include the entire previous search pool and all archived EAGLE hashes."""
    past = json.loads(old.MANIFEST.read_bytes())
    used = old.history(past["history"]["additionalPins"])
    for row in old.projects():
        prev.exclude(used, row)
    for item in past["selection"]["candidates"]:
        check(item["repo"] in inventory["pool"], "missing old candidate")
        if "commit" in item:
            check(item["commit"] in inventory["archives"], "missing historical revision")
    check(len(inventory["pool"]) == 200 and len(inventory["archives"]) == 81,
          "historical archive count changed")
    for repo in inventory["pool"]:
        used["repositories"].add(repo.casefold())
        old.remember(used, repo)
    for commit, hashes in inventory["archives"].items():
        used["revisions"].add(commit)
        for name, checksum in hashes.items():
            old.remember(used, name[:-4])
            used["files"].add(checksum)
    return used


def projects():
    source = json.loads(MANIFEST.read_bytes())
    check(prev.canonical(source) == PIN, "manifest drift")
    used = history(source["history"]["inventory"])
    exclusion = prev.canonical({k: sorted(v) for k, v in used.items()})
    check(exclusion == source["history"]["exclusionSHA256"], "exclusion drift")
    check(prev.canonical(source["selection"]) == source["selectionSHA256"], "selection drift")
    pool = source["selection"]["candidates"]
    check(pool == sorted(pool, key=lambda r: digest(("operating09/v1/" + r["repo"].lower()).encode())),
          "invalid candidate ranking")
    rejected = {entry["repo"] for entry in source["rejected"]}
    check(len(rejected) == len(source['rejected']) and len({r['repo'].lower() for r in pool}) == len(pool),
          'duplicated candidates')
    order = [p for p in pool if p["repo"] not in rejected]
    rows = source["projects"]
    check(len(rows) == 12 and len(order) >= 12, "expected twelve boards")
    for i, (row, expected) in enumerate(zip(rows, order[:12], strict=True), 1):
        check(all(row[k] == expected[k] for k in ("repo", "commit", "stem")), "wrong project")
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
        prev.exclude(used, row)
    return rows


def read_pairs(folder):
    """Verify local copies offline, returning {id: {"sch": bytes, "brd": bytes}}."""
    pairs = {}
    for row in projects():
        board = Path(folder) / row["id"]
        pair = {ext: (board / ("board." + ext)).read_bytes() for ext in KINDS}
        old.verify(row, pair)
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
        old.verify(row, pair)
        prev.store(folder, row, pair)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", action="store_true", help="retrieve the listed public files")
    args = parser.parse_args()
    print("verified EAGLE pairs", len((fetch if args.fetch else read_pairs)(args.folder)))
