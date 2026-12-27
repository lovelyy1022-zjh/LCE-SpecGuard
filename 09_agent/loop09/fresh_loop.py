"""Verify the public loop09 cohort and historical exclusions, offline by default."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "947b0ce2876fa3d9218c3772eb665b5bf5962eee26b09205344502d6f901abe4"
spec = spec_from_file_location("loop_previous", HERE.parent / "limits09" / "fresh_limits.py")
last = module_from_spec(spec)
spec.loader.exec_module(last)
a, prev, check, digest, KINDS = last.a, last.prev, last.check, last.digest, last.KINDS
classes, clue, aliases = last.classes, last.clue, last.aliases
RANK, structure, raw_file = last.RANK, last.structure, last.raw_file
LICENSES = last.LICENSES | {"GPL-2.0", "GPL-3.0", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause"}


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


def license_id(repo, readme, notice):
    """Check root notice and reject explicit restrictions or software-only notices."""
    intro = " ".join(readme.decode("utf8", "replace").lower().split())
    text = " ".join(notice.decode("utf8", "replace").lower().split())
    check(not re.search(r"(?:hardware|design files).{0,80}(?:proprietary|noncommercial|all rights reserved)", intro),
          "hardware restrictions")
    try:
        return last.license_id(repo, readme, notice)
    except ValueError:
        check(not re.search(r"(?:firmware|software|code).{0,32}(?:gpl|apache|bsd|licensed under)", intro)
              and "creativecommons.org" not in intro, "unconfirmed hardware license")
    if "gnu general public license" in text[:100] and "terms and conditions" in text and "no warranty" in text:
        if "version 3, 29 june 2007" in text[:180]:
            return "GPL-3.0"
        if "version 2, june 1991" in text[:180]:
            return "GPL-2.0"
    if "apache license version 2.0" in text[:100] and "limitations under the license" in text:
        return "Apache-2.0"
    if "redistribution and use in source and binary forms" in text and "this software is provided" in text:
        return "BSD-3-Clause" if "neither the name" in text else "BSD-2-Clause"
    raise ValueError("license not confirmed")



def order(row):
    return tuple(-min(row[k], 4) for k in RANK) + (
        digest(("loop09-v1/" + row["repo"]).encode()),)


def select(used, candidates):
    owners = set()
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

