"""Verify the targeted natural single-sided order-code supplement on unmodified EAGLE pairs."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "positive_sources.json"
PIN = "e9df27d89237dcf2444a78df7736e48dcebbf7987041f09fcca7d5770303ecbc"
spec = spec_from_file_location("release_main_history", HERE / "fresh_release.py")
main = module_from_spec(spec)
spec.loader.exec_module(main)
extra, check, digest = main.extra, main.check, main.digest


def layouts():
    known = main.layouts()
    for row in main.projects():
        known[row["files"]["brd"]["sha256"]] = row["patterns"]
    check(len(known) == 151, "layout history")
    return known


def exclusions():
    screen = extra.checked(MANIFEST, PIN)["selection"]
    used = extra.extend(main.exclusions(), screen["candidates"], screen["inventory"])
    check(extra.stamp(used) == screen["exclusionSHA256"], "wrong cumulative exclusions")
    return used


def structure(pair):
    saved = sys.path[:]
    try:
        sys.path.insert(0, str(main.BEFORE))
        import view_order
        check(Path(view_order.__file__).resolve() == main.BEFORE / "view_order.py", "wrong decoder")
        orders = view_order.inspect(pair)
    finally:
        sys.path[:] = saved
    eligible = set(main.prev.blind.eligible(pair))
    hits = set(orders).intersection(eligible)
    check(bool(hits), "no eligible decoded part")
    check(not any(orders[k]["discrepancy"] for k in hits), "pre-existing mismatch")
    return dict(elements=len(ET.fromstring(pair["brd"]).findall(".//elements/element")),
                eligible=len(eligible), orderAny=len(orders), orderEligible=len(hits),
                withMaker=sum(orders[k]["manufacturerPresent"] for k in hits))


def projects():
    data = extra.checked(MANIFEST, PIN)
    used = main.exclusions()
    check(extra.stamp(used) == data["history"]["exclusionSHA256"], "prior exclusions")
    screen = data["selection"]
    pool = {x["repo"].casefold(): x for x in screen["candidates"]}
    check(len(pool) == len(screen["candidates"]) == screen["checked"], "duplicate sources")
    check(set(pool) == set(screen["inventory"]), "wrong inventory")
    owners = main.historical_owners(used)
    check(not {repo.split("/")[0] for repo in pool}.intersection(owners), "historical owners")
    known = layouts()
    rows = data["projects"]
    check({r["repo"].casefold() for r in rows} ==
          {repo for repo, r in pool.items() if r["status"] == "selected"}, "incomplete selection")
    for i, row in enumerate(rows, 1):
        repo, rev = row["repo"], row["commit"]
        owner = repo.casefold().split("/")[0]
        item = pool[repo.casefold()]
        check(row["id"] == f"z{i:02}" and rev == item["commit"] and
              re.fullmatch("[a-f0-9]{40}", rev) and row["stem"] in item["paths"], "wrong source")
        check(row["license"]["id"] in main.LICENSES, "unverified license")
        check(row["structure"]["orderEligible"] == item["decodedEligible"] > 0, "no positions")
        marks = main.aliases(repo) | main.aliases(row["stem"])
        check(owner not in owners and not marks.intersection(used["aliases"]), "source family")
        main.prev.exclude(used, row)
        owners.add(owner)
        used["aliases"].update(marks)
        for k in ("readme", "notice", *main.KINDS):
            info = row["files"][k] if k in main.KINDS else row["license"][k]
            expected = main.prev.reference(repo, rev, info["path"], b"")["url"]
            check(info["url"] == expected and re.fullmatch("[a-f0-9]{64}", info["sha256"]), "pin")
            if k in main.KINDS:
                check(info["path"] == row["stem"] + "." + k, "mismatched EAGLE stem")
                check(info["sha256"] == screen["inventory"][repo.casefold()][info["path"]],
                      "design inventory")
        check(not any(old[k] == row["patterns"][k] for k in ("layout", "wiring")
                      for old in known.values()), "reused geometry")
        known[row["files"]["brd"]["sha256"]] = row["patterns"]
    return rows


def verify(row, pair):
    check(set(pair) == set(main.KINDS) and all(
        digest(pair[k]) == row["files"][k]["sha256"] for k in main.KINDS), "design changed")
    check(main.patterns(pair["brd"]) == row["patterns"], "physical signatures")
    check(structure(pair) == row["structure"], "order-code evidence changed")


def read_pairs(folder):
    result = {}
    for row in projects():
        pair = {k: (Path(folder) / row["id"] / ("board." + k)).read_bytes() for k in main.KINDS}
        verify(row, pair)
        result[row["id"]] = pair
    return result


def fetch(folder):
    for row in projects():
        def download(info):
            raw = main.raw_file(row["repo"], row["commit"], info["path"])
            check(digest(raw) == info["sha256"], "upstream changed")
            return raw
        lic = row["license"]
        check(main.license_id(row["repo"], download(lic["readme"]), download(lic["notice"]))
              == lic["id"], "license changed")
        pair = {k: download(row["files"][k]) for k in main.KINDS}
        verify(row, pair)
        main.prev.store(folder, row, pair)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    p = ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("folder", type=Path)
    p.add_argument("--fetch", action="store_true")
    args = p.parse_args()
    exclusions()
    print("Verified natural-positive EAGLE boards", len((fetch if args.fetch else read_pairs)(args.folder)))

