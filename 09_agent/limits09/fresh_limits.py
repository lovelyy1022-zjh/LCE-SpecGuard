"""Twelve additional distinct public hardware repositories, checked offline by default."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "5f6298d37daca21d9959e0c3332cc71eb32eadd25b93f43eb9c945e200a0d29c"
spec = spec_from_file_location("limits_previous", HERE.parent / "arbiter09" / "fresh_arbiter.py")
a = module_from_spec(spec)
spec.loader.exec_module(a)
prev, check, digest, KINDS = a.prev, a.check, a.digest, a.KINDS
classes, clue, aliases = a.classes, a.clue, a.aliases
RANK = a.RANK
LICENSES = {"CC-BY-SA-3.0", "CC-BY-SA-4.0", "CC-BY-4.0", "CC0-1.0", "MIT"}


def history(inventory):
    prior = json.loads(a.MANIFEST.read_bytes())
    check(prev.canonical(prior) == a.PIN, "prior manifest drift")
    used = a.history(prior["history"]["inventory"])
    pool = prior["selection"]["candidates"]
    check(set(inventory) == {r["commit"] for r in pool}, "archive coverage")
    for item in pool:
        used["repositories"].add(item["repo"].casefold())
        used["revisions"].add(item["commit"])
        used["aliases"].update(aliases(item["repo"]))
        a.old.remember(used, item["repo"])
        for path, checksum in inventory[item["commit"]].items():
            used["files"].add(checksum)
            a.old.remember(used, path[:-4])
            used["aliases"].update(aliases(path[:-4]))
    return used


def license_id(repo, readme, notice):
    """Require a pinned license notice. Avoid using a software-only license."""
    if repo.startswith(("adafruit/", "sparkfun/")):
        return a.old.license_id(repo, readme, notice)
    intro = " ".join(readme.decode("utf8", "replace").lower().split())
    text = " ".join(notice.decode("utf8", "replace").lower().split())
    check(not re.search(r"(?:hardware|design files).{0,80}(?:proprietary|noncommercial|all rights reserved)", intro),
          "hardware restrictions")
    if "creative commons legal code" in text or "creative commons" in text:
        if "attribution-sharealike 4.0 international" in text:
            return "CC-BY-SA-4.0"
        if "attribution 4.0 international" in text:
            return "CC-BY-4.0"
        if "cc0 1.0 universal" in text:
            return "CC0-1.0"
        if "attribution-sharealike 3.0 unported" in text:
            return "CC-BY-SA-3.0"
    if ("permission is hereby granted, free of charge" in text and
            "the software is provided" in text and "without warranty" in text and
            not re.search(r"(?:firmware|software|code).{0,24}(?:mit licen|licensed under)", intro) and
            "creativecommons.org" not in intro):
        return "MIT"
    if "attribution-sharealike" in text and "creativecommons.org/licenses/by-sa/4.0" in text:
        return "CC-BY-SA-4.0"
    raise ValueError("license not confirmed")


def structure(pair):
    stats = a.structure(pair)
    before = sys.path[:]
    try:
        sys.path[:0] = [str(HERE.parent / "field09"), str(HERE.parent)]
        from field_facts import analyze
        stats["passives"] = len(analyze(pair)[1])
    finally:
        sys.path[:] = before
    check(4 <= stats["passives"] <= 40 and stats["rcRefs"] <= 40, "RC count")
    return stats


def order(row):
    return tuple(-min(row[k], 4) for k in RANK) + (
        digest(("limits09-v1/" + row["repo"]).encode()),)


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


def raw_file(repo, rev, path):
    check(re.fullmatch("[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) and
          re.fullmatch("[0-9a-f]{40}", rev), "invalid origin")
    check(all(p not in ("", ".", "..") for p in (repo + "/" + path).split("/")) and
          "\\" not in path, "unsafe path")
    url = f"https://raw.githubusercontent.com/{repo}/{rev}/" + quote(path, safe="/")
    with urlopen(Request(url, headers={"User-Agent": "Public-hardware-structure-verification"}), timeout=32) as res:
        check(res.url == url, "unexpected redirect")
        blob = res.read(8_000_001)
    check(len(blob) <= 8_000_000, "oversized file")
    return blob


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
