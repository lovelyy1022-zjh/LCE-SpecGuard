"""Frozen public roles09 EAGLE sample. No network access when reading existing pairs."""
from collections import Counter, defaultdict
from itertools import zip_longest
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "55b95fad912b466d3c1c7c7a500e9308c9ec92b09126db91a69c97ccfde8139b"
spec = spec_from_file_location("roles_previous", HERE.parent / "operating09" / "fresh_operating.py")
op = module_from_spec(spec)
spec.loader.exec_module(op)
old = op.old
prev = old.prev
check, digest, KINDS = old.check, old.digest, old.KINDS


def history(inventory):
    """Exclude all reviewed archives and the previous discovery list, even skipped entries."""
    prior = json.loads(op.MANIFEST.read_bytes())
    used = op.history(prior["history"]["inventory"])
    for row in op.projects():
        prev.exclude(used, row)
    previous = prior["selection"]["candidates"]
    check(set(inventory["archives"]) == {item["commit"] for item in previous if "commit" in item},
          "previous archive coverage changed")
    for item in previous:
        check(item["repo"] in inventory["pool"], "previous candidate omitted")
        if "stem" in item:
            old.remember(used, item["stem"])
    for repo in inventory["pool"]:
        used["repositories"].add(repo.casefold())
        old.remember(used, repo)
    for commit, hashes in inventory["archives"].items():
        used["revisions"].add(commit)
        for name, checksum in hashes.items():
            old.remember(used, name[:-4])
            used["files"].add(checksum)
    return used


def structure(pair):
    """Counts only. No nominal estimates, faults, performance labels or probe output."""
    stats = old.structural(pair)
    eligible = set(prev.blind.eligible(pair))
    doc = prev.blind._parse(pair)
    sch, brd = doc["sch"], doc["brd"]
    part = {p.get("name"): p.get("deviceset") for p in sch.findall(".//parts/part")}
    packages = {p.get("name"): p.get("package") for p in brd.findall(".//elements/element")}
    pins = defaultdict(list)
    for net in sch.findall(".//nets/net"):
        for pin in net.findall("segment/pinref"):
            ref = pin.get("part", "")
            if ref.startswith(("R", "C")) and ref in part:
                pins[ref].append(net.attrib["name"])

    def role(label):
        label = label.upper()
        if label in {"GND", "AGND", "DGND", "PGND", "0V"}:
            return "ground"
        if re.fullmatch(r"\+?(?:VCC|VDD|VIN|VBUS|VUSB|RAW|\d+(?:\.\d+)?V\d*)", label):
            return "rail"
        if re.search("SDA|SCL", label):
            return "bus"
        if re.search("XTAL|OSC|^X[12]$", label):
            return "clock"
        return "signal"

    check(eligible <= pins.keys() & packages.keys(), "unmapped eligible site")
    exact = {r: (r[0], tuple(sorted(names))) for r, names in pins.items()}
    family = {r: (r[0], part[r], tuple(sorted(map(role, names)))) for r, names in pins.items()}
    package = {r: (r[0], pkg) for r, pkg in packages.items() if r and r.startswith(("R", "C"))}
    exact_n, family_n, pkg_n = (Counter(t.values()) for t in (exact, family, package))
    unique = {r for r in eligible if exact_n[exact[r]] == 1}
    isolated = {r for r in unique if family_n[family[r]] == 1}
    counts = dict(unique=len(unique), isolated=len(isolated),
                  packageAlone=sum(pkg_n[package[r]] == 1 for r in eligible),
                  isolatedPackageAlone=sum(pkg_n[package[r]] == 1 for r in isolated))
    return dict(stats, **counts)


def verify(row, pair):
    check(set(pair) == set(KINDS) and all(digest(pair[k]) == row["files"][k]["sha256"]
                                          for k in KINDS), "changed EAGLE file")
    check(structure(pair) == row["structure"], "eligibility drift")


def ranking(pool):
    def ranked(owner):
        return sorted([r for r in pool if r["repo"].startswith(owner + "/")],
                      key=lambda r: digest(("roles09/v1/" + r["repo"].lower()).encode()))
    return [entry for pair in zip_longest(ranked("sparkfun"), ranked("adafruit"))
            for entry in pair if entry]


def projects():
    source = json.loads(MANIFEST.read_bytes())
    check(prev.canonical(source) == PIN, "manifest drift")
    used = history(source["history"]["inventory"])
    exclusion = prev.canonical({k: sorted(v) for k, v in used.items()})
    check(exclusion == source["history"]["exclusionSHA256"], "exclusion drift")
    check(prev.canonical(source["selection"]) == source["selectionSHA256"], "selection drift")
    pool = source["selection"]["candidates"]
    check(pool == ranking(pool) and len({r["repo"].casefold() for r in pool}) == len(pool),
          "invalid candidate ranking")
    checked = source["selection"]["checked"]
    check(checked % 112 == 0 and 0 < checked <= len(pool), "invalid screen size")
    accepted = [r for r in pool[:checked] if "reason" not in r]
    order = sorted(accepted, key=lambda r: -min(2, r["isolated"]))
    rows = source["projects"]
    check(len(rows) == 12 and len(order) >= 12, "expected twelve boards")
    for i, (row, expected) in enumerate(zip(rows, order[:12], strict=True), 1):
        check(all(row[k] == expected[k] for k in ("repo", "commit", "stem")), "wrong project")
        check(row["structure"]["isolated"] == expected["isolated"], "changed stratum")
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
