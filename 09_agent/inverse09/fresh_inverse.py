"""Twelve pinned public EAGLE pairs for inverse09, with a fail-closed historical inventory."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "192ad324d4f66015eefd4eb2394bd54c154c06c15d1367d813281b3462aa2cba"
spec = spec_from_file_location("inverse_previous", HERE.parent / "reblind09" / "fresh_sources.py")
prev = module_from_spec(spec)
spec.loader.exec_module(prev)
check, digest, KINDS = prev.check, prev.digest, prev.KINDS


def remember(used, path):
    label = path.split("/")[-1]
    name, tokens = prev.prior.identity(label)
    if name:
        used["names"].add(name)
    used["families"].update(tokens)
    used["series"].update(prev.family([label]))


def history(pins):
    """Retain shortlisted projects even when never assigned to an earlier test."""
    used, _ = prev.history()
    for row in prev.projects():
        prev.exclude(used, row)
    for item in json.loads(prev.MANIFEST.read_bytes())["selection"]["candidates"]:
        used["repositories"].add(item["repo"].casefold())
        used["revisions"].add(item["commit"])
        for name in (item["repo"], item["stem"]):
            remember(used, name)
    check(len(pins) == 18 and len(used["repositories"]) == 116, "historical inventory drift")
    for pin in pins:
        used["files"].update(pin["hashes"].values())
        used["revisions"].add(pin["commit"])
        remember(used, pin["stem"])
    return used


def license_id(repo, readme, notice):
    readme, notice = [x.decode("utf8", "replace").lower() for x in (readme, notice)]
    if repo.startswith("adafruit/"):
        check("creative commons attribution/share-alike" in readme and
              "attribution-sharealike 3.0 unported" in notice, "hardware license not confirmed")
        return "CC-BY-SA-3.0"
    for version in ("4.0", "3.0"):
        pattern = r"hardware[^\n]*creativecommons.org/licenses/by-sa/" + re.escape(version) + "/"
        if re.search(pattern, readme) and re.search(pattern, notice):
            return "CC-BY-SA-" + version
    raise ValueError("hardware license not confirmed")


def structural(pair):
    stats = prev.structural(pair)
    check(stats["eligible"] >= 4, "too few eligible references")
    return stats


def projects():
    source = json.loads(MANIFEST.read_bytes())
    check(prev.canonical(source) == PIN, "manifest drift")
    used = history(source["history"]["additionalPins"])
    exclusion = prev.canonical({k: sorted(v) for k, v in used.items()})
    check(exclusion == source["history"]["exclusionSHA256"], "exclusion drift")
    check(prev.canonical(source["selection"]) == source["selectionSHA256"], "selection drift")
    pool = source["selection"]["candidates"]
    check(pool == sorted(pool, key=lambda r: digest(("inverse09/v1/" + r["repo"].lower()).encode())),
          "invalid candidate ranking")
    rejected = {entry["repo"] for entry in source["rejected"]}
    order = [p for p in pool if p["repo"] not in rejected]
    rows = source["projects"]
    check(len(rows) == 12 and len(order) >= 12, "expected twelve boards")
    for i, (row, expected) in enumerate(zip(rows, order[:12], strict=True), 1):
        check(all(row[k] == expected[k] for k in ("repo", "commit", "stem")), "wrong project")
        check(row["id"] == f"p{i:02}" and row["public"] is True and row["fork"] is False,
              "unexpected public project ID")
        check(re.fullmatch("[a-f0-9]{40}", row["commit"]), "unpinned commit")
        check(row["license"]["id"] == "CC-BY-SA-3.0", "unexpected license")
        check(set(row["files"]) == set(KINDS), "incomplete design")
        for key in ("readme", "notice", *KINDS):
            ref = row["files"][key] if key in KINDS else row["license"][key]
            url = prev.reference(row["repo"], row["commit"], ref["path"], b"")["url"]
            check(ref["url"] == url and re.fullmatch("[a-f0-9]{64}", ref["sha256"]), "bad link")
            if key in KINDS:
                check(ref["path"] == row["stem"] + "." + key, "wrong EAGLE stem")
        prev.exclude(used, row)
    return rows


def verify(row, pair):
    check(set(pair) == set(KINDS) and
          all(digest(pair[k]) == row["files"][k]["sha256"] for k in KINDS), "changed EAGLE file")
    check(structural(pair) == row["structure"], "eligibility drift")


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
    parser.add_argument("--fetch", action="store_true", help="retrieve the listed public files")
    args = parser.parse_args()
    print("verified EAGLE pairs", len((fetch if args.fetch else read_pairs)(args.folder)))
